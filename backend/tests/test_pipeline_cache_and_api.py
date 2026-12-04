"""
Pipeline, caching, invalidation, manual-edit preservation, retry, and API tests
using explicit TEST DOUBLE providers (NEVER registered as real default providers).
"""

from __future__ import annotations

import io
from typing import Dict, List
from PIL import Image
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.bubble import Bubble
from app.models.job import ProcessingJob
from app.models.ocr_result import OCRResult
from app.models.page import Page
from app.models.processing_run import ProcessingRun
from app.pipeline.orchestrator import run_page_detect_pipeline
from app.pipeline.worker import (
    claim_next_pending_job,
    process_chapter_detect_job,
    process_single_detect_page_job,
)
from app.providers.base import (
    DetectionProvider,
    ModelNotDownloadedError,
    OCRProvider,
    OCRResultData,
    ProviderHealth,
    Region,
)
from app.providers.registry import ProviderRegistry
from app.storage.file_store import FileStore
from tests.conftest import generate_test_image_bytes


class TestDoubleDetectionProvider(DetectionProvider):
    """TEST DOUBLE — deterministic detector for unit/integration tests without real ONNX models."""

    __test__ = False
    name = "test_double_detector"
    version = "0.0-test"
    capabilities = ["bubble", "text_bubble", "text_free"]
    supported_languages = ["*"]
    requires_gpu = False
    license = "TEST-DOUBLE"
    status = "IMPLEMENTED"

    def __init__(self, fail_on_width: int = -1):
        self.call_count = 0
        self.fail_on_width = fail_on_width

    def is_loaded(self) -> bool:
        return True

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            healthy=True,
            model_downloaded=True,
            loaded=True,
            message="TEST DOUBLE ready",
        )

    def detect(self, image: Image.Image) -> List[Region]:
        self.call_count += 1
        if self.fail_on_width > 0 and image.width == self.fail_on_width:
            raise RuntimeError("Simulated detector failure for test")
        w, h = image.size
        # Return two deterministic bubbles + one text_free box
        return [
            Region(bbox=(w * 0.55, 40.0, w * 0.90, min(h - 20.0, 240.0)), region_type="bubble", score=0.95),
            Region(bbox=(w * 0.58, 55.0, w * 0.87, min(h - 30.0, 220.0)), region_type="text_bubble", score=0.91),
            Region(bbox=(40.0, 50.0, w * 0.35, min(h - 20.0, 220.0)), region_type="bubble", score=0.88),
            Region(bbox=(60.0, 65.0, w * 0.32, min(h - 30.0, 200.0)), region_type="text_bubble", score=0.86),
            Region(bbox=(w * 0.40, min(h - 100.0, 280.0), w * 0.60, min(h - 10.0, 360.0)), region_type="text_free", score=0.65),
        ]


class TestDoubleOCRProvider(OCRProvider):
    """TEST DOUBLE — deterministic Japanese OCR for pipeline/cache/invalidation tests."""

    __test__ = False
    name = "test_double_ocr"
    version = "0.0-test"
    capabilities = ["ocr_vertical"]
    supported_languages = ["ja"]
    requires_gpu = False
    license = "TEST-DOUBLE"
    status = "IMPLEMENTED"

    def __init__(self, fail_once: bool = False):
        self.call_count = 0
        self.fail_once = fail_once

    def is_loaded(self) -> bool:
        return True

    def unload(self) -> None:
        return None

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            healthy=True,
            model_downloaded=True,
            loaded=True,
            message="TEST DOUBLE OCR ready",
        )

    def recognize(self, crop: Image.Image, lang_hint: str = "ja") -> OCRResultData:
        self.call_count += 1
        if self.fail_once and self.call_count == 1:
            raise RuntimeError("Simulated transient OCR crash")
        return OCRResultData(
            text="テストセリフ",
            lang="ja",
            confidence=0.92,
            orientation="vertical",
        )


def _build_test_double_registry(det: DetectionProvider, ocr: OCRProvider) -> ProviderRegistry:
    reg = ProviderRegistry()
    reg.register_detection(det)
    reg.register_ocr(ocr)
    return reg


def _setup_project_chapter_pages(client: TestClient, count: int = 1, width: int = 800, height: int = 1200):
    p = client.post("/api/v1/projects", json={"title": "M2a Test Manga"}).json()
    assert p["source_language"] == "ja"
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    ).json()

    files = []
    for idx in range(1, count + 1):
        img_bytes = generate_test_image_bytes(width=width, height=height, img_format="PNG", color="white")
        files.append(("files", (f"page_{idx:02d}.png", io.BytesIO(img_bytes), "image/png")))

    up = client.post(f"/api/v1/chapters/{c['id']}/upload", files=files).json()
    return p, c, up["accepted"]


def test_providers_endpoint_and_missing_model_error(client: TestClient, tmp_path, monkeypatch):
    """
    When local model files are missing, /providers reports model_downloaded=False
    and POST /pages/{id}/detect fails clearly with MODEL_NOT_DOWNLOADED guidance.
    """
    from app.config import Settings
    import app.services.job_service as job_svc
    import app.api.v1.providers as prov_api

    empty_models = tmp_path / "empty_models"
    empty_models.mkdir()
    isolated_settings = Settings(MODELS_ROOT=empty_models, STORAGE_ROOT=tmp_path / "storage")
    isolated_reg = ProviderRegistry.build_default(isolated_settings)

    monkeypatch.setattr(prov_api, "get_settings", lambda: isolated_settings)
    monkeypatch.setattr(prov_api, "get_provider_registry", lambda s=None: isolated_reg)
    monkeypatch.setattr(job_svc, "get_settings", lambda: isolated_settings)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: isolated_reg)

    res = client.get("/api/v1/providers")
    assert res.status_code == 200
    data = res.json()
    names = {p["name"]: p for p in data["providers"]}
    assert names["ogkalu_rtdetr_onnx"]["status"] == "IMPLEMENTED"
    assert names["ogkalu_rtdetr_onnx"]["model_downloaded"] is False
    assert names["manga_ocr_onnx"]["status"] == "IMPLEMENTED"
    assert names["manga_ocr_onnx"]["model_downloaded"] is False
    assert names["rapidocr_zh"]["status"] == "NOT_IMPLEMENTED"
    assert names["rapidocr_ko"]["status"] == "NOT_IMPLEMENTED"
    assert names["rapidocr_en"]["status"] == "IMPLEMENTED"
    assert names["rapidocr_en"]["model_downloaded"] is False
    assert set(data["implemented_ocr_languages"]) >= {"ja", "en"}

    # Attempting to enqueue detect without weights returns clear 409 with download instruction
    _, _, pages = _setup_project_chapter_pages(client, count=1)
    det_res = client.post(f"/api/v1/pages/{pages[0]['id']}/detect", json={})
    assert det_res.status_code == 409
    assert "download_models.py" in det_res.json()["error"]["message"]


def test_pipeline_cache_invalidation_manual_edits_and_api(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    det = TestDoubleDetectionProvider()
    ocr = TestDoubleOCRProvider()
    reg = _build_test_double_registry(det, ocr)

    import app.pipeline.orchestrator as orch
    import app.services.job_service as job_svc
    import app.services.bubble_service as bub_svc

    monkeypatch.setattr(orch, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(bub_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    _, _, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    # 1. First run executes detection + OCR
    ctx1 = run_page_detect_pipeline(db_session, page_id, registry=reg, file_store=temp_storage)
    assert ctx1.stage_statuses["detection"] == "completed"
    assert ctx1.stage_statuses["ocr"] == "completed"
    assert det.call_count == 1
    assert ocr.call_count == 3  # 2 speech + 1 text_free

    # Verify text_free was NOT defaulted to speech
    bubbles_res = client.get(f"/api/v1/pages/{page_id}/bubbles")
    assert bubbles_res.status_code == 200
    bubbles_data = bubbles_res.json()
    assert bubbles_data["total_count"] == 3
    unknown_items = [b for b in bubbles_data["bubbles"] if b["bubble_type"] == "unknown"]
    assert len(unknown_items) == 1
    assert unknown_items[0]["status"] == "needs_review"
    assert unknown_items[0]["needs_review"] is True
    assert "text_free" in unknown_items[0]["review_reasons"]

    speech_items = [b for b in bubbles_data["bubbles"] if b["bubble_type"] == "speech"]
    assert all(b["needs_review"] is False and b["review_reasons"] == [] for b in speech_items)

    # 2. Second run with unchanged inputs hits cache (ZERO model calls!)
    ctx2 = run_page_detect_pipeline(db_session, page_id, registry=reg, file_store=temp_storage)
    assert ctx2.stage_statuses["preprocessing"] == "cached"
    assert ctx2.stage_statuses["detection"] == "cached"
    assert ctx2.stage_statuses["ocr"] == "cached"
    assert ctx2.stage_statuses["reading_order"] == "cached"
    assert det.call_count == 1
    assert ocr.call_count == 3

    # 3. Manual OCR edit preserves history and invalidates downstream runs, NOT overwritten by rerun
    target_bubble = bubbles_data["bubbles"][0]
    edit_ocr = client.put(
        f"/api/v1/bubbles/{target_bubble['id']}/ocr",
        json={"source_text": "手動修正テキスト"},
    )
    assert edit_ocr.status_code == 200
    assert edit_ocr.json()["is_manual_edit"] is True

    # Force rerun with preserve_manual=True must keep manual OCR text!
    run_page_detect_pipeline(
        db_session, page_id, force=True, preserve_manual=True, registry=reg, file_store=temp_storage
    )
    refreshed = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    matched = [b for b in refreshed if b["current_ocr"] and b["current_ocr"]["source_text"] == "手動修正テキスト"]
    assert len(matched) == 1

    # 4. Manual geometry edit invalidates ONLY that bubble's OCR & triggers selective OCR on next run
    b_id = matched[0]["id"]
    upd_res = client.put(
        f"/api/v1/bubbles/{b_id}",
        json={"geometry": {"bbox": [450.0, 50.0, 710.0, 230.0]}},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["ocr_invalidated"] is True
    assert upd_res.json()["is_manual"] is True

    # Add manual bubble + reorder + delete
    add_res = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={
            "geometry": {"bbox": [100.0, 400.0, 300.0, 550.0]},
            "bubble_type": "narration",
            "source_text": "ナレーション",
        },
    )
    assert add_res.status_code == 201
    new_b_id = add_res.json()["id"]

    all_bubbles = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    reversed_orders = [
        {"bubble_id": b["id"], "reading_order": idx + 1}
        for idx, b in enumerate(reversed(all_bubbles))
    ]
    reord_res = client.patch(f"/api/v1/pages/{page_id}/bubbles/reorder", json={"orders": reversed_orders})
    assert reord_res.status_code == 200
    assert reord_res.json()["bubbles"][0]["id"] == all_bubbles[-1]["id"]
    assert reord_res.json()["bubbles"][0]["order_locked"] is True

    del_res = client.delete(f"/api/v1/bubbles/{new_b_id}")
    assert del_res.status_code == 204


def test_retry_skips_completed_stages_and_resumes_from_failed(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    det = TestDoubleDetectionProvider()
    flaky_ocr = TestDoubleOCRProvider(fail_once=True)
    reg = _build_test_double_registry(det, flaky_ocr)

    import app.pipeline.orchestrator as orch
    import app.services.job_service as job_svc
    import app.pipeline.worker as worker_mod

    monkeypatch.setattr(orch, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    _, _, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    # Enqueue detect job -> worker runs -> OCR fails on first crop
    job_res = client.post(f"/api/v1/pages/{page_id}/detect", json={})
    assert job_res.status_code == 202
    job_id = job_res.json()["id"]
    assert job_res.json()["is_simulation"] is False

    claimed = claim_next_pending_job(db_session, job_types=("detect_page",))
    assert claimed == job_id
    ok = process_single_detect_page_job(job_id)
    assert ok is False
    assert det.call_count == 1

    # Retry endpoint creates retry job -> detection MUST hit cache (det.call_count stays 1!)
    retry_res = client.post(f"/api/v1/pages/{page_id}/retry", json={})
    assert retry_res.status_code == 202
    retry_job_id = retry_res.json()["id"]
    assert retry_res.json()["retry_count"] == 1

    claimed2 = claim_next_pending_job(db_session, job_types=("detect_page",))
    assert claimed2 == retry_job_id
    ok2 = process_single_detect_page_job(retry_job_id)
    assert ok2 is True
    assert det.call_count == 1  # Detection was cached, NOT re-run!

    runs = list(db_session.scalars(select(ProcessingRun).where(ProcessingRun.job_id == retry_job_id)).all())
    by_stage = {r.stage_name: r.status for r in runs}
    assert by_stage["preprocessing"] == "cached"
    assert by_stage["detection"] == "cached"
    assert by_stage["ocr"] == "completed"
    assert by_stage["reading_order"] == "completed"


def test_chapter_detect_isolates_single_page_failure(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """If page 2 in a 3-page chapter fails, pages 1 and 3 still complete cleanly."""
    det = TestDoubleDetectionProvider(fail_on_width=777)
    ocr = TestDoubleOCRProvider()
    reg = _build_test_double_registry(det, ocr)

    import app.pipeline.orchestrator as orch
    import app.services.job_service as job_svc

    monkeypatch.setattr(orch, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    p = client.post("/api/v1/projects", json={"title": "Chapter Fault Isolation"}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    ).json()

    files = [
        ("files", ("p1.png", io.BytesIO(generate_test_image_bytes(800, 1000, "PNG")), "image/png")),
        ("files", ("p2_fail.png", io.BytesIO(generate_test_image_bytes(777, 1000, "PNG")), "image/png")),
        ("files", ("p3.png", io.BytesIO(generate_test_image_bytes(800, 1000, "PNG")), "image/png")),
    ]
    up = client.post(f"/api/v1/chapters/{c['id']}/upload", files=files).json()
    pages = up["accepted"]

    ch_job_res = client.post(f"/api/v1/chapters/{c['id']}/detect", json={})
    assert ch_job_res.status_code == 202
    ch_job_id = ch_job_res.json()["id"]

    claimed = claim_next_pending_job(db_session, job_types=("detect_chapter",))
    assert claimed == ch_job_id
    process_chapter_detect_job(ch_job_id)

    job_detail = client.get(f"/api/v1/jobs/{ch_job_id}").json()
    assert job_detail["status"] == "completed"
    assert job_detail["current_stage"] == "DETECT_CHAPTER_PARTIAL"
    assert job_detail["sub_jobs_summary"]["completed"] == 2
    assert job_detail["sub_jobs_summary"]["failed"] == 1

    # Verify individual page statuses
    p1 = db_session.get(Page, pages[0]["id"])
    p2 = db_session.get(Page, pages[1]["id"])
    p3 = db_session.get(Page, pages[2]["id"])
    assert p1.status == "detected"
    assert p2.status == "failed"
    assert p3.status == "detected"
