"""
Backend tests for M2b-1 features:
- is_ignored flag toggle, independence from needs_review/status, and ignored_count
- detect mode='keep_manual' vs mode='reset_all' (manual bubbles, order_locked, is_ignored, manual OCR)
- panels + ocr_history + ignored_count in GET /pages/{id}/bubbles & page summaries
- low_resolution flag strictly governed by LOW_RESOLUTION_LONG_EDGE_THRESHOLD
- Alembic migration 0004 upgrade -> downgrade -> upgrade -> check on isolated SQLite DB
"""

from __future__ import annotations

import io
from pathlib import Path
from PIL import Image, ImageDraw
import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.pipeline.worker import claim_next_pending_job, process_single_detect_page_job
from app.storage.file_store import FileStore
from tests.conftest import generate_test_image_bytes
from tests.test_pipeline_cache_and_api import (
    TestDoubleDetectionProvider,
    TestDoubleOCRProvider,
    _build_test_double_registry,
    _setup_project_chapter_pages,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _patch_test_doubles(monkeypatch, temp_storage: FileStore):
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
    return det, ocr, reg


def _run_detect_via_api_and_worker(
    client: TestClient,
    db_session: Session,
    page_id: str,
    payload: dict,
):
    res = client.post(f"/api/v1/pages/{page_id}/detect", json=payload)
    assert res.status_code == 202, res.text
    job_id = res.json()["id"]
    claimed = claim_next_pending_job(db_session, job_types=("detect_page",))
    assert claimed == job_id
    ok = process_single_detect_page_job(job_id)
    assert ok is True
    return res.json()


def test_is_ignored_toggle_independent_and_counts(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    _patch_test_doubles(monkeypatch, temp_storage)
    _, chapter, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})

    initial = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert initial["total_count"] == 3
    assert initial["ignored_count"] == 0
    assert initial["needs_review_count"] == 1  # the text_free item

    speech_b = next(b for b in initial["bubbles"] if b["bubble_type"] == "speech")
    unknown_b = next(b for b in initial["bubbles"] if b["bubble_type"] == "unknown")
    assert speech_b["is_ignored"] is False
    assert speech_b["needs_review"] is False
    assert len(speech_b["ocr_history"]) == 1

    # Ignore both a clean speech bubble and a needs_review unknown bubble
    r1 = client.put(f"/api/v1/bubbles/{speech_b['id']}", json={"is_ignored": True})
    assert r1.status_code == 200
    assert r1.json()["is_ignored"] is True
    # is_ignored MUST stay independent from status / needs_review
    assert r1.json()["status"] == speech_b["status"]
    assert r1.json()["needs_review"] is False

    r2 = client.put(f"/api/v1/bubbles/{unknown_b['id']}", json={"is_ignored": True})
    assert r2.status_code == 200
    assert r2.json()["is_ignored"] is True
    assert r2.json()["status"] == "needs_review"
    assert r2.json()["needs_review"] is True

    # Both GET /pages/{id}/bubbles and GET /chapters/{id}/pages reflect ignored_count=2
    # AND exclude ignored bubbles from needs_review_count / thumbnail !N badge
    after_ignore = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert after_ignore["ignored_count"] == 2
    assert after_ignore["needs_review_count"] == 0

    ch_pages = client.get(f"/api/v1/chapters/{chapter['id']}/pages").json()
    assert len(ch_pages) == 1
    assert ch_pages[0]["bubble_count"] == 3
    assert ch_pages[0]["ignored_count"] == 2
    assert ch_pages[0]["needs_review_count"] == 0

    # Un-ignore one clean bubble via PATCH -> needs_review_count stays 0
    r3 = client.patch(f"/api/v1/bubbles/{speech_b['id']}", json={"is_ignored": False})
    assert r3.status_code == 200
    assert r3.json()["is_ignored"] is False

    after_unignore = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert after_unignore["ignored_count"] == 1
    assert after_unignore["needs_review_count"] == 0

    # Un-ignore unknown_b -> needs_review_count & thumbnail !N restore back to 1
    r4 = client.patch(f"/api/v1/bubbles/{unknown_b['id']}", json={"is_ignored": False})
    assert r4.status_code == 200
    assert client.get(f"/api/v1/pages/{page_id}/bubbles").json()["needs_review_count"] == 1
    assert client.get(f"/api/v1/chapters/{chapter['id']}/pages").json()[0]["needs_review_count"] == 1


def test_detect_mode_keep_manual_vs_reset_all(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    det, _, _ = _patch_test_doubles(monkeypatch, temp_storage)
    _, _, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    # 1. Initial detect
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    assert det.call_count == 1
    bubbles = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert len(bubbles) == 3

    auto_speech = [b for b in bubbles if b["bubble_type"] == "speech"]
    b0, b1 = auto_speech[0], auto_speech[1]
    unknown_b = next(b for b in bubbles if b["bubble_type"] == "unknown")

    # Apply manual changes:
    # (a) Edit OCR on b0
    ocr_res = client.put(f"/api/v1/bubbles/{b0['id']}/ocr", json={"source_text": "手動編集済み"})
    assert ocr_res.status_code == 200

    # (b) Lock order via reorder on b1 -> order 1
    reord_res = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/reorder",
        json={
            "orders": [
                {"bubble_id": b1["id"], "reading_order": 1},
                {"bubble_id": b0["id"], "reading_order": 2},
                {"bubble_id": unknown_b["id"], "reading_order": 3},
            ]
        },
    )
    assert reord_res.status_code == 200

    # (c) Mark unknown_b as ignored
    ign_res = client.put(f"/api/v1/bubbles/{unknown_b['id']}", json={"is_ignored": True})
    assert ign_res.status_code == 200

    # (d) Add a manual bubble (non-overlapping AND one overlapping b0? use distinct bbox so all 4 exist)
    man_res = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={
            "geometry": {"bbox": [120.0, 700.0, 320.0, 900.0]},
            "bubble_type": "narration",
            "reading_order": 4,
            "source_text": "マニュアル枠",
            "is_ignored": True,
        },
    )
    assert man_res.status_code == 201
    man_id = man_res.json()["id"]

    # 2. Re-run detect with mode='keep_manual', force=True (forces real re-detection!)
    job_km = _run_detect_via_api_and_worker(
        client, db_session, page_id, {"mode": "keep_manual", "force": True}
    )
    assert job_km["params"]["mode"] == "keep_manual"
    assert job_km["params"]["preserve_manual"] is True
    assert det.call_count == 2

    kept = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert kept["total_count"] == 4
    assert kept["ignored_count"] == 2

    # Manual bubble kept with original id, text, order_locked, and is_ignored
    man_after = next((b for b in kept["bubbles"] if b["id"] == man_id), None)
    assert man_after is not None
    assert man_after["is_manual"] is True
    assert man_after["is_ignored"] is True
    assert man_after["order_locked"] is True
    assert man_after["current_ocr"]["source_text"] == "マニュアル枠"

    # Manual OCR edit on overlapping auto bubble kept + ocr_history intact
    b0_after = next(
        b for b in kept["bubbles"] if b["current_ocr"] and b["current_ocr"]["source_text"] == "手動編集済み"
    )
    assert b0_after["order_locked"] is True

    # Auto unknown bubble kept its is_ignored=True across forced re-detect
    unk_after = next(b for b in kept["bubbles"] if b["bubble_type"] == "unknown")
    assert unk_after["is_ignored"] is True
    assert unk_after["order_locked"] is True

    # 3. Re-run detect with mode='reset_all' -> MUST wipe ALL manual bubbles, edits, locks, and ignores
    job_reset = _run_detect_via_api_and_worker(
        client, db_session, page_id, {"mode": "reset_all"}
    )
    assert job_reset["params"]["mode"] == "reset_all"
    assert job_reset["params"]["preserve_manual"] is False
    assert det.call_count == 3

    reset_data = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert reset_data["total_count"] == 3
    assert reset_data["ignored_count"] == 0
    assert all(b["is_manual"] is False for b in reset_data["bubbles"])
    assert all(b["order_locked"] is False for b in reset_data["bubbles"])
    assert all(b["is_ignored"] is False for b in reset_data["bubbles"])
    assert not any(
        b["current_ocr"] and b["current_ocr"]["source_text"] == "手動編集済み"
        for b in reset_data["bubbles"]
    )


def test_page_bubbles_exposes_xycut_panels_and_providers_worker_command(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    _patch_test_doubles(monkeypatch, temp_storage)

    # Check providers endpoint exposes canonical worker_command
    prov_res = client.get("/api/v1/providers")
    assert prov_res.status_code == 200
    prov_data = prov_res.json()
    assert prov_data["worker_command"] == "cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker"

    # Build a synthetic 2-panel stacked page so XY-cut splits cleanly with strict confidence
    img = Image.new("RGB", (800, 1200), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 30, 770, 560], fill=(205, 210, 218), outline=(20, 20, 20), width=4)
    draw.rectangle([30, 620, 770, 1160], fill=(205, 210, 218), outline=(20, 20, 20), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    p = client.post("/api/v1/projects", json={"title": "Panel API Test"}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    ).json()
    up = client.post(
        f"/api/v1/chapters/{c['id']}/upload",
        files=[("files", ("panels.png", io.BytesIO(buf.getvalue()), "image/png"))],
    ).json()
    page_id = up["accepted"][0]["id"]

    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})

    res = client.get(f"/api/v1/pages/{page_id}/bubbles")
    assert res.status_code == 200
    data = res.json()
    assert data["panel_split_used"] is True
    assert data["panel_split_fallback"] is False
    assert data["panel_split_confidence"] == "strict"
    assert data["ignored_count"] == 0
    assert len(data["panels"]) == 2
    assert [pn["order"] for pn in data["panels"]] == [1, 2]
    assert all(len(pn["bbox"]) == 4 for pn in data["panels"])
    # Speech bubbles lie inside top panel -> assigned panel_id
    assert data["bubbles"][0]["panel_id"] == data["panels"][0]["panel_id"]


def test_low_resolution_flag_uses_single_config_threshold(
    client: TestClient,
    monkeypatch,
):
    import app.services.page_service as page_svc
    import app.services.bubble_service as bub_svc

    # 850x950 image (long edge = 950px)
    img_bytes = generate_test_image_bytes(width=850, height=950, img_format="PNG", color="white")
    p = client.post("/api/v1/projects", json={"title": "LowRes Config Test"}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    ).json()
    up = client.post(
        f"/api/v1/chapters/{c['id']}/upload",
        files=[("files", ("midres.png", io.BytesIO(img_bytes), "image/png"))],
    ).json()
    page_id = up["accepted"][0]["id"]

    # Default threshold=800 -> 950 >= 800 -> low_resolution=False
    monkeypatch.setattr(page_svc, "get_settings", lambda: Settings(LOW_RESOLUTION_LONG_EDGE_THRESHOLD=800))
    monkeypatch.setattr(bub_svc, "get_settings", lambda: Settings(LOW_RESOLUTION_LONG_EDGE_THRESHOLD=800))
    assert client.get(f"/api/v1/chapters/{c['id']}/pages").json()[0]["low_resolution"] is False
    assert client.get(f"/api/v1/pages/{page_id}/bubbles").json()["low_resolution"] is False

    # Override single backend threshold=1000 -> 950 < 1000 -> low_resolution=True
    monkeypatch.setattr(page_svc, "get_settings", lambda: Settings(LOW_RESOLUTION_LONG_EDGE_THRESHOLD=1000))
    monkeypatch.setattr(bub_svc, "get_settings", lambda: Settings(LOW_RESOLUTION_LONG_EDGE_THRESHOLD=1000))
    ch_page = client.get(f"/api/v1/chapters/{c['id']}/pages").json()[0]
    bub_page = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert ch_page["low_resolution"] is True
    assert "1000px" in (ch_page["low_resolution_warning"] or "")
    assert bub_page["low_resolution"] is True
    assert "1000px" in (bub_page["low_resolution_warning"] or "")


def test_alembic_migration_0004_upgrade_downgrade_upgrade_and_check(
    tmp_path: Path,
    monkeypatch,
):
    mig_db = tmp_path / "alembic_0004_check.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{mig_db}")
    get_settings.cache_clear()

    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    try:
        # 1. Upgrade to head (includes 0004_m2b_bubble_is_ignored)
        alembic_command.upgrade(cfg, "head")
        engine = create_engine(f"sqlite:///{mig_db}")
        try:
            cols_head = {c["name"]: c for c in inspect(engine).get_columns("bubbles")}
            assert "is_ignored" in cols_head
            assert cols_head["is_ignored"]["nullable"] is False
        finally:
            engine.dispose()

        # 2. Downgrade 0004 -> 0003
        alembic_command.downgrade(cfg, "0003_m2a_bubbles_ocr_runs")
        engine = create_engine(f"sqlite:///{mig_db}")
        try:
            cols_0003 = {c["name"] for c in inspect(engine).get_columns("bubbles")}
            assert "is_ignored" not in cols_0003
        finally:
            engine.dispose()

        # 3. Re-upgrade 0003 -> head and verify default + alembic check
        alembic_command.upgrade(cfg, "head")
        alembic_command.check(cfg)

        engine = create_engine(f"sqlite:///{mig_db}")
        try:
            cols_reup = {c["name"] for c in inspect(engine).get_columns("bubbles")}
            assert "is_ignored" in cols_reup
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO projects (id, title, source_language, target_language, reading_direction, translation_style, status, created_at, updated_at) "
                        "VALUES ('p1', 'T', 'ja', 'vi', 'rtl', 'natural', 'active', '2026-01-01', '2026-01-01')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO chapters (id, project_id, title, chapter_number, status, created_at) "
                        "VALUES ('c1', 'p1', 'C1', 1, 'draft', '2026-01-01')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO pages (id, chapter_id, page_number, original_path, original_filename, width, height, file_size, checksum, status, created_at) "
                        "VALUES ('pg1', 'c1', 1, 'a.png', 'a.png', 800, 1200, 100, 'abc', 'pending', '2026-01-01')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO bubbles (id, page_id, bubble_type, geometry, reading_order, confidence, status, is_manual, order_locked, created_at, updated_at) "
                        "VALUES ('b1', 'pg1', 'speech', '{\"bbox\":[10,10,100,100]}', 1, 0.9, 'detected', 0, 0, '2026-01-01', '2026-01-01')"
                    )
                )
                row = conn.execute(text("SELECT is_ignored FROM bubbles WHERE id='b1'")).fetchone()
                assert row is not None and bool(row[0]) is False
        finally:
            engine.dispose()
    finally:
        get_settings.cache_clear()


def test_batch_ignore_and_restore_bubbles_atomic(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    _patch_test_doubles(monkeypatch, temp_storage)
    _, chapter, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    data = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert data["total_count"] == 3
    ids = [b["id"] for b in data["bubbles"]]

    # Batch ignore 2 bubbles in one atomic request
    res_ignore = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/batch",
        json={"bubble_ids": ids[:2], "is_ignored": True},
    )
    assert res_ignore.status_code == 200
    body_ign = res_ignore.json()
    assert body_ign["ignored_count"] == 2
    assert body_ign["bubbles"][0]["is_ignored"] is True
    assert body_ign["bubbles"][1]["is_ignored"] is True
    assert body_ign["bubbles"][2]["is_ignored"] is False

    # Page summary also reflects ignored_count=2
    ch_pages = client.get(f"/api/v1/chapters/{chapter['id']}/pages").json()
    assert ch_pages[0]["ignored_count"] == 2

    # Invalid bubble_id fails cleanly without partial mutation
    bad_res = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/batch",
        json={"bubble_ids": [ids[2], "non-existent-id"], "is_ignored": True},
    )
    assert bad_res.status_code == 422
    check_after_bad = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert check_after_bad["ignored_count"] == 2

    # Batch restore
    res_restore = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/batch",
        json={"bubble_ids": ids[:2], "is_ignored": False},
    )
    assert res_restore.status_code == 200
    assert res_restore.json()["ignored_count"] == 0


def test_manual_bbox_clamping_min_size_rerun_and_delete_reindex(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    _patch_test_doubles(monkeypatch, temp_storage)
    _, _, pages = _setup_project_chapter_pages(client, count=1, width=800, height=1200)
    page_id = pages[0]["id"]

    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    initial = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert initial["total_count"] == 3

    # 1. Manual bubble partially out-of-bounds clamps cleanly inside (0..800, 0..1200)
    clamp_res = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={
            "geometry": {"bbox": [-25.0, 900.0, 840.0, 1250.0]},
            "bubble_type": "speech",
            "source_text": "クランプ確認",
        },
    )
    assert clamp_res.status_code == 201
    created = clamp_res.json()
    assert created["geometry"]["bbox"] == [0.0, 900.0, 800.0, 1200.0]
    assert created["reading_order"] == 4

    # 2. Completely outside or smaller than 8x8 after clamping is rejected
    tiny_res = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={"geometry": {"bbox": [10.0, 10.0, 15.0, 15.0]}},
    )
    assert tiny_res.status_code == 422

    oob_res = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={"geometry": {"bbox": [797.0, 10.0, 840.0, 100.0]}},
    )
    assert oob_res.status_code == 422

    # 3. Updating geometry clamps cleanly, marks is_manual=True, invalidates OCR, and rerun restores OCR
    b0 = initial["bubbles"][0]
    upd_geom = client.put(
        f"/api/v1/bubbles/{b0['id']}",
        json={"geometry": {"bbox": [-10.0, 40.0, 200.0, 240.0]}},
    )
    assert upd_geom.status_code == 200
    assert upd_geom.json()["geometry"]["bbox"] == [0.0, 40.0, 200.0, 240.0]
    assert upd_geom.json()["is_manual"] is True
    assert upd_geom.json()["ocr_invalidated"] is True
    assert upd_geom.json()["needs_review"] is True

    rerun = client.post(f"/api/v1/bubbles/{b0['id']}/ocr/rerun")
    assert rerun.status_code == 200
    assert rerun.json()["ocr_invalidated"] is False
    assert rerun.json()["current_ocr"]["status"] == "valid"

    # 4. Reclassifying text_free ('unknown') to 'speech' removes text_free flag cleanly
    # WITHOUT auto-marking status as 'reviewed'
    unk = next(b for b in initial["bubbles"] if b["bubble_type"] == "unknown")
    assert unk["needs_review"] is True
    reclass = client.put(
        f"/api/v1/bubbles/{unk['id']}",
        json={"bubble_type": "speech"},
    )
    assert reclass.status_code == 200
    assert reclass.json()["status"] == "detected"
    assert reclass.json()["needs_review"] is False
    assert reclass.json()["review_reasons"] == []

    # 5. Deleting #2 re-indexes remaining reading orders sequentially 1..N (no gaps)
    all_now = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert [b["reading_order"] for b in all_now] == [1, 2, 3, 4]
    del_target = all_now[1]["id"]
    del_res = client.delete(f"/api/v1/bubbles/{del_target}")
    assert del_res.status_code == 204
    after_del = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert len(after_del) == 3
    assert [b["reading_order"] for b in after_del] == [1, 2, 3]


def test_auto_and_rerun_ocr_never_mark_reviewed_or_clear_needs_review(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    from app.providers.base import OCRResultData

    class MutableOCRProvider(TestDoubleOCRProvider):
        def __init__(self) -> None:
            super().__init__()
            self.next_text = "こんにちは"
            self.next_conf = 0.96

        def recognize(self, image, lang_hint=None):
            self.call_count += 1
            return OCRResultData(
                text=self.next_text,
                confidence=self.next_conf,
                orientation="vertical",
                lang=lang_hint or "ja",
            )

    det = TestDoubleDetectionProvider()
    ocr = MutableOCRProvider()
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

    # Low OCR confidence during auto detect -> OCR MUST stay needs_review & never 'reviewed'
    ocr.next_text = "ぼんやり"
    ocr.next_conf = 0.45
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    res_low = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    for b in res_low["bubbles"]:
        assert b["status"] == "needs_review"
        assert b["needs_review"] is True
        assert "ocr_low" in b["review_reasons"]

    # Reclassifying text_free ('unknown') while ocr_low still present MUST keep needs_review=True
    unk = next(b for b in res_low["bubbles"] if b["bubble_type"] == "unknown")
    reclass_low = client.put(
        f"/api/v1/bubbles/{unk['id']}",
        json={"bubble_type": "speech"},
    )
    assert reclass_low.status_code == 200
    assert reclass_low.json()["status"] == "needs_review"
    assert reclass_low.json()["needs_review"] is True
    assert "text_free" not in reclass_low.json()["review_reasons"]
    assert "ocr_low" in reclass_low.json()["review_reasons"]

    # User explicitly edits OCR text -> marks 'reviewed' and clears needs_review
    speech_b = next(b for b in res_low["bubbles"] if b["bubble_type"] == "speech")
    manual_edit = client.put(
        f"/api/v1/bubbles/{speech_b['id']}/ocr",
        json={"source_text": "確認済みテキスト", "orientation": "vertical"},
    )
    assert manual_edit.status_code == 200
    after_manual = next(
        b
        for b in client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
        if b["id"] == speech_b["id"]
    )
    assert after_manual["status"] == "reviewed"
    assert after_manual["needs_review"] is False

    # Re-running OCR via /ocr/rerun with clean high-conf OCR resets reviewed -> detected (NOT reviewed)
    ocr.next_text = "新しい認識結果"
    ocr.next_conf = 0.97
    rerun_clean = client.post(f"/api/v1/bubbles/{speech_b['id']}/ocr/rerun")
    assert rerun_clean.status_code == 200
    assert rerun_clean.json()["status"] == "detected"
    assert rerun_clean.json()["current_ocr"]["is_manual_edit"] is False

    # Explicit status='reviewed' cleared again if /ocr/rerun yields low-conf/empty OCR
    client.put(f"/api/v1/bubbles/{speech_b['id']}", json={"status": "reviewed"})
    ocr.next_text = ""
    ocr.next_conf = 0.0
    rerun_empty = client.post(f"/api/v1/bubbles/{speech_b['id']}/ocr/rerun")
    assert rerun_empty.status_code == 200
    assert rerun_empty.json()["status"] == "needs_review"
    assert rerun_empty.json()["needs_review"] is True
    assert "ocr_empty" in rerun_empty.json()["review_reasons"]


def test_manual_reorder_sets_order_locked_and_persists_through_keep_manual(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    _patch_test_doubles(monkeypatch, temp_storage)
    _, _, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    initial = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    orig_bubbles = initial["bubbles"]
    assert len(orig_bubbles) == 3
    assert all(b["order_locked"] is False for b in orig_bubbles)

    # Manually reorder: [orig_bubbles[2], orig_bubbles[0], orig_bubbles[1]]
    desired_order = [orig_bubbles[2], orig_bubbles[0], orig_bubbles[1]]
    desired_ids = [b["id"] for b in desired_order]
    desired_bboxes = [b["geometry"]["bbox"] for b in desired_order]

    reorder_res = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/reorder",
        json={
            "orders": [
                {"bubble_id": desired_ids[0], "reading_order": 1},
                {"bubble_id": desired_ids[1], "reading_order": 2},
                {"bubble_id": desired_ids[2], "reading_order": 3},
            ]
        },
    )
    assert reorder_res.status_code == 200
    reordered = reorder_res.json()["bubbles"]
    assert [b["id"] for b in reordered] == desired_ids
    assert [b["reading_order"] for b in reordered] == [1, 2, 3]
    assert all(b["order_locked"] is True for b in reordered)

    # 1. Re-run detect with mode='keep_manual' (force=False cached detect) keeps IDs & locked order
    _run_detect_via_api_and_worker(
        client, db_session, page_id, {"mode": "keep_manual", "force": False}
    )
    after_cached = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert [b["id"] for b in after_cached] == desired_ids
    assert [b["reading_order"] for b in after_cached] == [1, 2, 3]
    assert all(b["order_locked"] is True for b in after_cached)

    # 2. Re-run detect with mode='keep_manual' (force=True re-detection + reading_order stage)
    # preserves SAME bubble IDs, reading_order & order_locked by bbox IoU >= 0.50
    _run_detect_via_api_and_worker(
        client, db_session, page_id, {"mode": "keep_manual", "force": True}
    )
    after_forced = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert [b["id"] for b in after_forced] == desired_ids
    assert [b["geometry"]["bbox"] for b in after_forced] == desired_bboxes
    assert [b["reading_order"] for b in after_forced] == [1, 2, 3]
    assert all(b["order_locked"] is True for b in after_forced)


def test_force_redetect_preserves_matched_bubble_ids_and_ocr_history(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    from app.models.ocr_result import OCRResult
    from app.providers.base import OCRResultData, Region

    class MutableDetectionProvider(TestDoubleDetectionProvider):
        def __init__(self) -> None:
            super().__init__()
            self.regions = [
                Region(bbox=(420.0, 40.0, 720.0, 220.0), region_type="bubble", score=0.90),
                Region(bbox=(450.0, 60.0, 690.0, 200.0), region_type="text_bubble", score=0.92),
                Region(bbox=(60.0, 300.0, 310.0, 500.0), region_type="bubble", score=0.88),
                Region(bbox=(85.0, 320.0, 285.0, 480.0), region_type="text_bubble", score=0.91),
                Region(bbox=(500.0, 700.0, 720.0, 900.0), region_type="text_free", score=0.75),
            ]

        def detect(self, image):
            self.call_count += 1
            return list(self.regions)

    class MutableOCRProvider(TestDoubleOCRProvider):
        def __init__(self) -> None:
            super().__init__()
            self.prefix = "R1"
            self.conf = 0.94

        def recognize(self, image, lang_hint=None):
            self.call_count += 1
            return OCRResultData(
                text=f"{self.prefix}_{self.call_count}",
                confidence=self.conf,
                orientation="vertical",
                lang=lang_hint or "ja",
            )

    det = MutableDetectionProvider()
    ocr = MutableOCRProvider()
    reg = _build_test_double_registry(det, ocr)

    import app.pipeline.orchestrator as orch
    import app.services.job_service as job_svc
    import app.services.bubble_service as bub_svc

    monkeypatch.setattr(orch, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(bub_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    _, _, pages = _setup_project_chapter_pages(client, count=1, width=800, height=1200)
    page_id = pages[0]["id"]

    # Round 1: initial detect
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    r1 = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert len(r1) == 3

    b_auto = next(b for b in r1 if abs(b["geometry"]["bbox"][0] - 420.0) < 5)
    b_manual_ocr = next(b for b in r1 if abs(b["geometry"]["bbox"][0] - 60.0) < 5)
    b_drop = next(b for b in r1 if abs(b["geometry"]["bbox"][0] - 500.0) < 5)
    b_auto_id = b_auto["id"]
    b_manual_id = b_manual_ocr["id"]
    b_drop_id = b_drop["id"]
    r1_auto_ocr_id = b_auto["current_ocr"]["id"]
    r1_auto_text = b_auto["current_ocr"]["source_text"]

    # Edit OCR manually on b_manual_ocr -> history now has 2 records (R1 auto + manual edit)
    edit_res = client.put(
        f"/api/v1/bubbles/{b_manual_id}/ocr",
        json={"source_text": "手動修正のまま", "orientation": "vertical"},
    )
    assert edit_res.status_code == 200

    # Round 2 (force=True):
    # - b_auto shifts slightly & changes score (IoU >= 0.50) -> SAME ID, updated bbox/conf & new auto OCR + kept history
    # - b_manual_ocr shifts slightly -> SAME ID & manual OCR kept untouched
    # - b_drop disappears (unmatched & unedited/unlocked/unignored) -> deleted
    # - b_new appears at bottom left -> gets new ID
    det.regions = [
        Region(bbox=(428.0, 45.0, 725.0, 224.0), region_type="bubble", score=0.96),
        Region(bbox=(456.0, 65.0, 694.0, 204.0), region_type="text_bubble", score=0.97),
        Region(bbox=(65.0, 305.0, 314.0, 504.0), region_type="bubble", score=0.91),
        Region(bbox=(90.0, 325.0, 288.0, 484.0), region_type="text_bubble", score=0.93),
        Region(bbox=(60.0, 780.0, 280.0, 960.0), region_type="bubble", score=0.95),
        Region(bbox=(80.0, 800.0, 260.0, 940.0), region_type="text_bubble", score=0.95),
    ]
    ocr.prefix = "R2"
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual", "force": True})

    r2 = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert len(r2) == 3
    r2_ids = {b["id"] for b in r2}
    assert b_auto_id in r2_ids
    assert b_manual_id in r2_ids
    assert b_drop_id not in r2_ids

    b_auto_r2 = next(b for b in r2 if b["id"] == b_auto_id)
    assert b_auto_r2["geometry"]["bbox"] == [428.0, 45.0, 725.0, 224.0]
    assert b_auto_r2["confidence"] == pytest.approx(0.96, abs=0.01)
    assert b_auto_r2["ocr_history_count"] == 2
    assert b_auto_r2["current_ocr"]["source_text"].startswith("R2_")
    assert b_auto_r2["ocr_history"][1]["id"] == r1_auto_ocr_id
    assert b_auto_r2["ocr_history"][1]["source_text"] == r1_auto_text
    assert b_auto_r2["ocr_history"][1]["is_current"] is False

    b_manual_r2 = next(b for b in r2 if b["id"] == b_manual_id)
    assert b_manual_r2["current_ocr"]["source_text"] == "手動修正のまま"
    assert b_manual_r2["current_ocr"]["is_manual_edit"] is True
    assert b_manual_r2["status"] == "reviewed"
    assert b_manual_r2["ocr_history_count"] == 2

    b_new = next(b for b in r2 if b["id"] not in {b_auto_id, b_manual_id})
    assert b_new["geometry"]["bbox"] == [60.0, 780.0, 280.0, 960.0]

    # Mark b_new as ignored, then drop it in Round 3 -> MUST NOT be deleted because is_ignored=True
    ign_new = client.put(f"/api/v1/bubbles/{b_new['id']}", json={"is_ignored": True})
    assert ign_new.status_code == 200

    # Round 3 (force=True): b_auto and b_manual STILL keep exact same IDs, b_auto OCR history grows to 3
    det.regions = [
        Region(bbox=(425.0, 42.0, 722.0, 221.0), region_type="bubble", score=0.98),
        Region(bbox=(454.0, 62.0, 691.0, 201.0), region_type="text_bubble", score=0.98),
        Region(bbox=(62.0, 302.0, 311.0, 502.0), region_type="bubble", score=0.92),
        Region(bbox=(87.0, 322.0, 286.0, 482.0), region_type="text_bubble", score=0.94),
    ]
    ocr.prefix = "R3"
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual", "force": True})

    r3 = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert {b["id"] for b in r3} == {b_auto_id, b_manual_id, b_new["id"]}

    b_auto_r3 = next(b for b in r3 if b["id"] == b_auto_id)
    assert b_auto_r3["ocr_history_count"] == 3
    assert b_auto_r3["current_ocr"]["source_text"].startswith("R3_")

    # Verify directly in DB that all 3 OCRResult rows belong to b_auto_id with exactly 1 is_current=True
    db_session.expire_all()
    db_ocrs = list(
        db_session.scalars(select(OCRResult).where(OCRResult.bubble_id == b_auto_id)).all()
    )
    assert len(db_ocrs) == 3
    assert sum(1 for o in db_ocrs if o.is_current) == 1
    assert sum(1 for o in db_ocrs if not o.is_current) == 2

    # Ignored unmatched bubble b_new survived without disappearing
    b_new_r3 = next(b for b in r3 if b["id"] == b_new["id"])
    assert b_new_r3["is_ignored"] is True


def test_geometry_merge_preserves_protected_fields_and_overlap_rule(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    Prove:
    1) POST /pages/{id}/bubbles strips user-forged protected keys and sets source_class='manual', bubble_bbox=None.
    2) PUT/PATCH /bubbles/{id} MERGES bbox/text_regions onto existing geometry: protected detector/panel
       fields (bubble_bbox, source_class, orientation_hint, panel_bbox, panel_order, panel_split_confidence)
       survive edits when new_bbox stays within old bubble_bbox (center inside & intersection >= 50%),
       and unlinks bubble_bbox + source_class='manual' when moved outside while keeping panel/orientation fields.
    """
    from app.providers.base import OCRResultData, Region
    import app.pipeline.orchestrator as orch
    import app.services.job_service as job_svc
    import app.services.bubble_service as bub_svc

    class _MergeDetProvider(TestDoubleDetectionProvider):
        def detect(self, image):
            return [
                Region(bbox=(100.0, 100.0, 420.0, 420.0), region_type="bubble", score=0.98),
                Region(bbox=(140.0, 140.0, 380.0, 380.0), region_type="text_bubble", score=0.97),
            ]

    class _MergeOcrProvider(TestDoubleOCRProvider):
        def recognize(self, image, lang_hint=None):
            return OCRResultData(
                text="テスト台詞",
                confidence=0.95,
                orientation="vertical",
                lang=lang_hint or "ja",
            )

    reg = _build_test_double_registry(_MergeDetProvider(), _MergeOcrProvider())
    monkeypatch.setattr(orch, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(job_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(bub_svc, "get_provider_registry", lambda s=None: reg)
    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)

    proj = client.post("/api/v1/projects", json={"title": "Merge Geometry Audit"}).json()
    chap = client.post(
        f"/api/v1/projects/{proj['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    ).json()
    from PIL import ImageDraw

    panel_img = Image.new("RGB", (800, 1000), (255, 255, 255))
    pdraw = ImageDraw.Draw(panel_img)
    pdraw.rectangle([30, 30, 770, 470], fill=(205, 210, 218), outline=(20, 20, 20), width=4)
    pdraw.rectangle([30, 500, 770, 960], fill=(205, 210, 218), outline=(20, 20, 20), width=4)
    pdraw.ellipse([100, 100, 420, 420], fill=(255, 255, 255), outline=(10, 10, 10), width=3)
    pbuf = io.BytesIO()
    panel_img.save(pbuf, format="PNG")
    up_res = client.post(
        f"/api/v1/chapters/{chap['id']}/upload",
        files=[("files", ("panels_01.png", pbuf.getvalue(), "image/png"))],
    )
    assert up_res.status_code == 200
    page_id = up_res.json()["accepted"][0]["id"]

    # 1. Manual POST strips forged protected fields
    man = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={
            "geometry": {
                "bbox": [480.0, 480.0, 620.0, 620.0],
                "bubble_bbox": [460.0, 460.0, 640.0, 640.0],
                "source_class": "bubble+text_bubble",
                "orientation_hint": "horizontal",
                "panel_order": 99,
                "panel_bbox": [0.0, 0.0, 50.0, 50.0],
                "panel_split_confidence": "forged",
            },
            "bubble_type": "speech",
        },
    )
    assert man.status_code == 201
    man_geom = man.json()["geometry"]
    assert man_geom["bubble_bbox"] is None
    assert man_geom["source_class"] == "manual"
    assert "orientation_hint" not in man_geom
    assert "panel_order" not in man_geom
    assert "panel_bbox" not in man_geom
    assert "panel_split_confidence" not in man_geom

    # Run detection + reading_order so auto bubble holds real protected detector & panel fields
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "reset_all"})
    bubbles = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    assert len(bubbles) == 1
    b = bubbles[0]
    bid = b["id"]
    orig_geom = b["geometry"]
    assert orig_geom["bubble_bbox"] == [100.0, 100.0, 420.0, 420.0]
    assert orig_geom["source_class"] == "bubble+text_bubble"
    assert orig_geom.get("orientation_hint") is not None
    assert orig_geom.get("panel_order") is not None
    assert orig_geom.get("panel_bbox") is not None
    assert orig_geom.get("panel_split_confidence") is not None

    # 2. Shift/shrink bbox inside bubble_bbox AND try forging protected keys -> protected keys MUST stay intact
    upd_in = client.put(
        f"/api/v1/bubbles/{bid}",
        json={
            "geometry": {
                "bbox": [150.0, 150.0, 360.0, 360.0],
                "bubble_bbox": [1.0, 1.0, 20.0, 20.0],
                "source_class": "hacked",
                "orientation_hint": "hacked",
                "panel_bbox": [0.0, 0.0, 9.0, 9.0],
                "panel_order": 888,
                "panel_split_confidence": "hacked",
            }
        },
    )
    assert upd_in.status_code == 200
    g_in = upd_in.json()["geometry"]
    assert g_in["bbox"] == [150.0, 150.0, 360.0, 360.0]
    assert g_in["text_regions"] == [[150.0, 150.0, 360.0, 360.0]]
    assert g_in["bubble_bbox"] == [100.0, 100.0, 420.0, 420.0]
    assert g_in["source_class"] == "bubble+text_bubble"
    assert g_in["orientation_hint"] == orig_geom["orientation_hint"]
    assert g_in["panel_bbox"] == orig_geom["panel_bbox"]
    assert g_in["panel_order"] == orig_geom["panel_order"]
    assert g_in["panel_split_confidence"] == orig_geom["panel_split_confidence"]

    # 3. Expand asymmetrically where center stays inside old_bb BUT overlap ratio < 0.50 -> MUST unlink bubble_bbox
    # bbox [380, 120, 780, 400]: width=400, center x=580 > 420 AND overlap = 40/400 = 10% < 50%
    upd_out = client.patch(
        f"/api/v1/bubbles/{bid}",
        json={"geometry": {"bbox": [350.0, 150.0, 750.0, 360.0]}},
    )
    assert upd_out.status_code == 200
    g_out = upd_out.json()["geometry"]
    assert g_out["bubble_bbox"] is None
    assert g_out["source_class"] == "manual"
    # Non-bubble protected metadata STILL preserved!
    assert g_out["orientation_hint"] == orig_geom["orientation_hint"]
    assert g_out["panel_bbox"] == orig_geom["panel_bbox"]
    assert g_out["panel_order"] == orig_geom["panel_order"]
    assert g_out["panel_split_confidence"] == orig_geom["panel_split_confidence"]


def test_punctuation_only_group_and_explicit_single_or_batch_review_only(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    Verify:
    1) Punctuation/symbol-only OCR (…, ..., !!, ?, ・・) does NOT set ocr_low or count toward needs_review,
       is exposed under is_punctuation_only + punctuation_only_count (matching chapter page badge),
       and remains editable by the user.
    2) Single PUT /bubbles/{id} and PATCH /pages/{id}/bubbles/batch-review mark non-ignored regions 'reviewed',
       skipping is_ignored regions; auto-OCR and /ocr/rerun NEVER auto-mark 'reviewed'.
    """
    from app.providers.base import OCRResultData

    class PunctOCRProvider(TestDoubleOCRProvider):
        def __init__(self) -> None:
            super().__init__()
            self.seq = ["...", "セリフA", "!!"]

        def recognize(self, image, lang_hint=None):
            idx = self.call_count
            self.call_count += 1
            text = self.seq[idx] if idx < len(self.seq) else "通常のセリフ"
            return OCRResultData(
                text=text,
                confidence=0.42,  # below 0.88 threshold for all bubbles
                orientation="vertical",
                lang=lang_hint or "ja",
            )

    det = TestDoubleDetectionProvider()
    ocr = PunctOCRProvider()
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

    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    res = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    bubbles = res["bubbles"]
    assert len(bubbles) == 3

    punct_b = next(b for b in bubbles if (b.get("current_ocr") or {}).get("source_text") == "...")
    speech_low = next(b for b in bubbles if (b.get("current_ocr") or {}).get("source_text") == "セリフA")
    text_free_punct = next(b for b in bubbles if b["bubble_type"] == "unknown")

    # "..." in speech bubble: is_punctuation_only=True, NO ocr_low, NOT in needs_review; status synced to 'detected'
    assert punct_b["is_punctuation_only"] is True
    assert "ocr_low" not in punct_b["review_reasons"]
    assert punct_b["needs_review"] is False
    assert punct_b["status"] == "detected"  # Single source of truth: synced with resolve_bubble_review_state

    # Real low-conf text still triggers ocr_low & needs_review
    assert speech_low["is_punctuation_only"] is False
    assert "ocr_low" in speech_low["review_reasons"]
    assert speech_low["needs_review"] is True
    assert speech_low["status"] == "needs_review"

    # "!!" inside text_free: ocr_low suppressed, only structural text_free flag remains; goes to needs_review (NOT punct tab)
    assert text_free_punct["is_punctuation_only"] is True
    assert "ocr_low" not in text_free_punct["review_reasons"]
    assert text_free_punct["review_reasons"] == ["text_free"]
    assert text_free_punct["needs_review"] is True
    assert text_free_punct["status"] == "needs_review"

    assert res["punctuation_only_count"] == 1  # ONLY punct_b (text_free_punct belongs to needs_review)
    assert res["needs_review_count"] == 2  # speech_low + text_free_punct only (NOT punct_b)
    # Mutual exclusion + sum invariant for page bubbles
    in_review = [b for b in bubbles if b["needs_review"] or b["ocr_invalidated"]]
    in_punct = [b for b in bubbles if b["is_punctuation_only"] and not b["needs_review"] and not b["ocr_invalidated"]]
    in_ok = [b for b in bubbles if not b["needs_review"] and not b["ocr_invalidated"] and not b["is_punctuation_only"]]
    assert len(in_review) == res["needs_review_count"]
    assert len(in_punct) == res["punctuation_only_count"]
    assert len(in_review) + len(in_punct) + len(in_ok) == len(bubbles)

    # Page thumbnail summary matches needs_review_count cleanly
    page_summary = client.get(f"/api/v1/pages/{page_id}").json()
    assert page_summary["needs_review_count"] == 2

    # User can still edit OCR text of a punctuation-only bubble
    edit_punct = client.put(
        f"/api/v1/bubbles/{punct_b['id']}/ocr",
        json={"source_text": "……!", "orientation": "vertical"},
    )
    assert edit_punct.status_code == 200
    assert edit_punct.json()["source_text"] == "……!"

    # Mark speech_low as ignored so batch-review skips ignored bubbles cleanly
    client.put(f"/api/v1/bubbles/{speech_low['id']}", json={"is_ignored": True})
    batch_rev = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/batch-review",
        json={"bubble_ids": [speech_low["id"], text_free_punct["id"]], "reviewed": True},
    )
    assert batch_rev.status_code == 200
    b_map = {b["id"]: b for b in batch_rev.json()["bubbles"]}
    assert b_map[text_free_punct["id"]]["status"] == "reviewed"
    assert b_map[text_free_punct["id"]]["needs_review"] is False
    assert b_map[speech_low["id"]]["status"] == "needs_review"  # skipped because is_ignored=True
    assert batch_rev.json()["needs_review_count"] == 0  # ignored speech_low excluded from needs_review_count / !N
    assert client.get(f"/api/v1/pages/{page_id}").json()["needs_review_count"] == 0

    # Re-running OCR MUST reset reviewed back to needs_review / detected (never keep 'reviewed')
    ocr.seq.append("別の低信頼テキスト")
    rerun_res = client.post(f"/api/v1/bubbles/{text_free_punct['id']}/ocr/rerun")
    assert rerun_res.status_code == 200
    assert rerun_res.json()["status"] == "needs_review"
    assert rerun_res.json()["needs_review"] is True


def test_get_page_bubbles_has_no_db_side_effects(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    GET /pages/{id}/bubbles (and page summary endpoints) MUST NOT mutate Bubble.status,
    Bubble.updated_at, or commit any DB write even when persisted status is stale.
    """
    from app.models.bubble import Bubble

    _patch_test_doubles(monkeypatch, temp_storage)
    _, chapter, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]
    _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})

    db_session.expire_all()
    bubbles_before = list(
        db_session.scalars(select(Bubble).where(Bubble.page_id == page_id)).all()
    )
    speech_b = next(b for b in bubbles_before if b.bubble_type == "speech")
    # Simulate historical drift like tora #15: DB says 'needs_review', computed says 'detected'
    speech_b.status = "needs_review"
    db_session.commit()
    db_session.expire_all()

    snapshot_before = {
        b.id: (b.status, b.updated_at, dict(b.geometry or {}))
        for b in db_session.scalars(select(Bubble).where(Bubble.page_id == page_id)).all()
    }

    res_bubbles = client.get(f"/api/v1/pages/{page_id}/bubbles")
    assert res_bubbles.status_code == 200
    resp_speech = next(b for b in res_bubbles.json()["bubbles"] if b["id"] == speech_b.id)
    assert resp_speech["needs_review"] is False
    assert resp_speech["status"] == "detected"

    assert client.get(f"/api/v1/pages/{page_id}").status_code == 200
    assert client.get(f"/api/v1/chapters/{chapter['id']}/pages").status_code == 200

    db_session.expire_all()
    for b in db_session.scalars(select(Bubble).where(Bubble.page_id == page_id)).all():
        prev_status, prev_updated_at, prev_geom = snapshot_before[b.id]
        assert b.status == prev_status, f"GET unexpectedly modified DB status on {b.id}"
        assert b.updated_at == prev_updated_at, f"GET unexpectedly modified updated_at on {b.id}"
        assert dict(b.geometry or {}) == prev_geom


def test_cross_class_dedup_protects_ignored_or_manual_on_keep_manual(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    When cross-class dedup suppresses an overlapping text_free inside a bubble+text_bubble:
    - An untouched auto text_free duplicate in DB is cleanly removed on re-detect.
    - A user-ignored (is_ignored=True) text_free in DB is NEVER accidentally deleted under keep_manual.
    """
    from app.models.bubble import Bubble
    from app.providers.base import Region

    det, _ocr, _reg = _patch_test_doubles(monkeypatch, temp_storage)
    _, _, pages = _setup_project_chapter_pages(client, count=1)
    page_id = pages[0]["id"]

    # Seed DB directly with existing bubble+text_bubble + overlapping text_free duplicates (tora #11/#14 style)
    det_regions = [
        Region(bbox=(100.0, 100.0, 240.0, 260.0), region_type="bubble", score=0.90),
        Region(bbox=(130.0, 130.0, 210.0, 230.0), region_type="text_bubble", score=0.90),
        Region(bbox=(130.0, 130.0, 210.0, 230.0), region_type="text_free", score=0.55),
        Region(bbox=(350.0, 350.0, 510.0, 530.0), region_type="bubble", score=0.92),
        Region(bbox=(400.0, 400.0, 460.0, 480.0), region_type="text_bubble", score=0.92),
        Region(bbox=(400.0, 400.0, 460.0, 480.0), region_type="text_free", score=0.50),
    ]
    monkeypatch.setattr(det, "detect", lambda img: list(det_regions))

    # Pre-insert one user-ignored text_free duplicate and one untouched auto text_free duplicate
    b_ign = Bubble(
        page_id=page_id,
        bubble_type="unknown",
        geometry={
            "bbox": [130.0, 130.0, 210.0, 230.0],
            "text_regions": [[130.0, 130.0, 210.0, 230.0]],
            "source_class": "text_free",
        },
        reading_order=1,
        confidence=0.55,
        status="needs_review",
        is_manual=False,
        order_locked=False,
        is_ignored=True,
    )
    b_auto_dup = Bubble(
        page_id=page_id,
        bubble_type="unknown",
        geometry={
            "bbox": [400.0, 400.0, 460.0, 480.0],
            "text_regions": [[400.0, 400.0, 460.0, 480.0]],
            "source_class": "text_free",
        },
        reading_order=2,
        confidence=0.50,
        status="needs_review",
        is_manual=False,
        order_locked=False,
        is_ignored=False,
    )
    db_session.add_all([b_ign, b_auto_dup])
    db_session.commit()
    ign_id = b_ign.id
    auto_dup_id = b_auto_dup.id

    _run_detect_via_api_and_worker(
        client, db_session, page_id, {"mode": "keep_manual", "force": True}
    )

    after = client.get(f"/api/v1/pages/{page_id}/bubbles").json()["bubbles"]
    ids_after = {b["id"] for b in after}
    # Fresh detection emits 2 grouped bubble+text_bubble (both duplicate text_free detections suppressed)
    speech_items = [b for b in after if b["geometry"].get("source_class") == "bubble+text_bubble"]
    assert len(speech_items) == 2
    # User-ignored bubble is preserved, untouched stale auto text_free is gone
    assert ign_id in ids_after
    assert auto_dup_id not in ids_after


def test_providers_supported_languages_en_blocked_and_project_language_change_unlocks_and_clears_mismatch(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    """
    1) GET /api/v1/providers dynamically exposes implemented_ocr_languages (['ja']).
    2) Detecting on a project with source_language='en' is blocked (409) before creating a job.
    3) Page in project 'en' containing Kana text returns language_mismatch_warning on GET /pages/{id}/bubbles.
    4) Updating project source_language 'en' -> 'ja' via PATCH /projects/{id} clears the mismatch warning and unlocks detection.
    """
    from app.models.bubble import Bubble
    from app.models.ocr_result import OCRResult

    _patch_test_doubles(monkeypatch, temp_storage)

    prov_res = client.get("/api/v1/providers")
    assert prov_res.status_code == 200
    prov_body = prov_res.json()
    assert prov_body["implemented_ocr_languages"] == ["en", "ja"]
    assert prov_body["default_source_language"] == "ja"

    # Create project with unsupported 'zh' -> detection blocked with 409
    zh_res = client.post(
        "/api/v1/projects",
        json={"title": "Manhua ZH", "source_language": "zh", "target_language": "vi"},
    )
    assert zh_res.status_code == 201
    zh_c_res = client.post(
        f"/api/v1/projects/{zh_res.json()['id']}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    )
    assert zh_c_res.status_code == 201
    zh_up_res = client.post(
        f"/api/v1/chapters/{zh_c_res.json()['id']}/upload",
        files=[("files", ("p1.png", generate_test_image_bytes(), "image/png"))],
    )
    assert zh_up_res.status_code == 200
    zh_page_id = zh_up_res.json()["accepted"][0]["id"]
    det_blocked = client.post(f"/api/v1/pages/{zh_page_id}/detect", json={"mode": "keep_manual"})
    assert det_blocked.status_code == 409

    # Create project with 'en' (now supported for OCR, but Kana text triggers language mismatch warning)
    p_res = client.post(
        "/api/v1/projects",
        json={"title": "Bleach EN", "source_language": "en", "target_language": "vi"},
    )
    assert p_res.status_code == 201
    project_id = p_res.json()["id"]
    c_res = client.post(
        f"/api/v1/projects/{project_id}/chapters",
        json={"title": "Ch 1", "chapter_number": 1},
    )
    assert c_res.status_code == 201
    chapter_id = c_res.json()["id"]
    up_res = client.post(
        f"/api/v1/chapters/{chapter_id}/upload",
        files=[("files", ("p1.png", generate_test_image_bytes(), "image/png"))],
    )
    assert up_res.status_code == 200
    page_id = up_res.json()["accepted"][0]["id"]

    # Add a bubble with Japanese Kana OCR on that page -> GET /pages/{id}/bubbles flags language mismatch
    b = Bubble(
        page_id=page_id,
        bubble_type="speech",
        geometry={"bbox": [10.0, 10.0, 100.0, 100.0], "source_class": "bubble+text_bubble"},
        reading_order=1,
        confidence=0.9,
        status="detected",
    )
    db_session.add(b)
    db_session.flush()
    db_session.add(
        OCRResult(
            bubble_id=b.id,
            provider="manga_ocr_onnx",
            provider_version="1.0",
            source_text="おまえはもう死んでいる",
            detected_language="ja",
            confidence=0.95,
            orientation="vertical",
            is_manual_edit=False,
            is_current=True,
            status="valid",
        )
    )
    db_session.commit()

    page_bubbles_en = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert page_bubbles_en["project_source_language"] == "en"
    assert page_bubbles_en["language_mismatch_warning"] is not None
    assert "Tiếng Nhật" in page_bubbles_en["language_mismatch_warning"]

    # Update project source_language 'en' -> 'ja' -> warning clears & detect unlocks
    patch_res = client.patch(f"/api/v1/projects/{project_id}", json={"source_language": "ja"})
    assert patch_res.status_code == 200
    assert patch_res.json()["source_language"] == "ja"

    page_bubbles_ja = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert page_bubbles_ja["project_source_language"] == "ja"
    assert page_bubbles_ja["language_mismatch_warning"] is None

    det_ok = _run_detect_via_api_and_worker(client, db_session, page_id, {"mode": "keep_manual"})
    assert det_ok["status"] == "pending"





