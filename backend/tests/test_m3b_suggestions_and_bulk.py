"""
M3b Addendum Backend Tests:
1. Configurable, language-agnostic suggestions ("Có thể là lời dẫn/thoại") for text_free regions
   with synthetic multilingual data + negative cases (low OCR, ocr_suspect, short/noisy, edge margin,
   credit/chapter/URL patterns, is_ignored).
2. Explicit accept (one / all) and dismiss (persistent) WITHOUT automatic mutation.
3. Bulk bubble_type update excluding is_ignored bubbles + strict invalidation of existing inpaint assets/runs.
"""

from __future__ import annotations

import io
from typing import Any, Dict
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engines.suggestions import evaluate_text_free_suggestion
from app.models.bubble import Bubble
from app.models.ocr_result import OCRResult
from app.pipeline.worker import claim_next_pending_job, process_claimed_job
from app.storage.file_store import FileStore


def _create_page_and_upload(client: TestClient, width: int = 800, height: int = 1200) -> Dict[str, Any]:
    proj = client.post("/api/v1/projects", json={"title": "M3b Suggestion Project"}).json()
    chap = client.post(
        f"/api/v1/projects/{proj['id']}/chapters",
        json={"title": "Chapter 1", "chapter_number": 1},
    ).json()
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([120, 120, 320, 260], fill=(255, 255, 255), outline=(15, 15, 15), width=3)
    draw.text((160, 175), "Hello", fill=(10, 10, 10))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    up = client.post(
        f"/api/v1/chapters/{chap['id']}/upload",
        files=[("files", ("01.png", buf.getvalue(), "image/png"))],
    )
    assert up.status_code == 200
    return up.json()["accepted"][0]


def _add_synthetic_text_free_bubble(
    db: Session,
    page_id: str,
    *,
    order: int,
    bbox: list[float],
    text: str,
    ocr_conf: float = 0.94,
    is_ignored: bool = False,
    source_class: str = "text_free",
    bubble_type: str = "unknown",
    ocr_status: str = "valid",
    lang: str = "en",
) -> str:
    b = Bubble(
        page_id=page_id,
        bubble_type=bubble_type,
        geometry={"bbox": bbox, "text_regions": [bbox], "source_class": source_class},
        reading_order=order,
        confidence=0.82,
        status="needs_review" if bubble_type == "unknown" else "detected",
        is_manual=False,
        order_locked=False,
        is_ignored=is_ignored,
    )
    db.add(b)
    db.flush()
    ocr = OCRResult(
        bubble_id=b.id,
        provider="synthetic",
        provider_version="1.0",
        source_text=text,
        detected_language=lang,
        confidence=ocr_conf,
        orientation="horizontal",
        is_manual_edit=False,
        is_current=True,
        status=ocr_status,
    )
    db.add(ocr)
    db.commit()
    return b.id


def test_suggestion_heuristics_multilingual_config_and_negative_gates():
    settings = get_settings()
    common_box = [140.0, 240.0, 420.0, 320.0]

    # Positive multilingual narrative/dialogue text_free (English, Vietnamese, Japanese, Korean)
    for text in (
        "Meanwhile, outside the rain began to fall.",
        "Đêm hôm đó trời đổ mưa lớn hơn.",
        "その夜、空が急に暗くなった。",
        "그날 밤 하늘이 갑자기 어두워졌다.",
    ):
        res = evaluate_text_free_suggestion(
            bubble_type="unknown",
            source_class="text_free",
            is_ignored=False,
            suggestion_dismissed=False,
            ocr_text=text,
            ocr_confidence=0.92,
            ocr_status="valid",
            bbox=common_box,
            crop_boxes=[common_box],
            page_width=800,
            page_height=1200,
            settings=settings,
        )
        assert res is not None, f"Expected suggestion for multilingual text: {text}"
        assert res.suggested_type == "narration"
        assert res.suggestion_label == "Có thể là lời dẫn/thoại"

    # Respects configurable SUGGESTION_DEFAULT_TARGET_TYPE
    custom = settings.model_copy(update={"SUGGESTION_DEFAULT_TARGET_TYPE": "speech"})
    res_speech = evaluate_text_free_suggestion(
        bubble_type="unknown",
        source_class="text_free",
        is_ignored=False,
        suggestion_dismissed=False,
        ocr_text="Wait right there!",
        ocr_confidence=0.95,
        ocr_status="valid",
        bbox=common_box,
        crop_boxes=[common_box],
        page_width=800,
        page_height=1200,
        settings=custom,
    )
    assert res_speech is not None and res_speech.suggested_type == "speech"

    # Negative 1: OCR below configured threshold
    assert evaluate_text_free_suggestion(
        bubble_type="unknown",
        source_class="text_free",
        is_ignored=False,
        suggestion_dismissed=False,
        ocr_text="Meanwhile in town.",
        ocr_confidence=settings.SUGGESTION_MIN_OCR_CONFIDENCE - 0.05,
        ocr_status="valid",
        bbox=common_box,
        crop_boxes=[common_box],
        page_width=800,
        page_height=1200,
        settings=settings,
    ) is None

    # Negative 2: ocr_suspect repetition / hallucination
    assert evaluate_text_free_suggestion(
        bubble_type="unknown",
        source_class="text_free",
        is_ignored=False,
        suggestion_dismissed=False,
        ocr_text="ああああああ",
        ocr_confidence=0.99,
        ocr_status="valid",
        bbox=common_box,
        crop_boxes=[common_box],
        page_width=800,
        page_height=1200,
        settings=settings,
    ) is None

    # Negative 3: Too short / noisy / all-caps SFX / digits only
    for bad_text in ("あ", "!?!?", "12345", "BOOM"):
        assert evaluate_text_free_suggestion(
            bubble_type="unknown",
            source_class="text_free",
            is_ignored=False,
            suggestion_dismissed=False,
            ocr_text=bad_text,
            ocr_confidence=0.99,
            ocr_status="valid",
            bbox=common_box,
            crop_boxes=[common_box],
            page_width=800,
            page_height=1200,
            settings=settings,
        ) is None, f"Should reject noisy/non-sentence text: {bad_text}"

    # Negative 4: Too close to left/right/top/bottom page edges (on 800x1200 page)
    for edge_box in (
        [4.0, 200.0, 120.0, 260.0],     # hugs left margin
        [690.0, 200.0, 792.0, 260.0],   # hugs right margin
        [200.0, 5.0, 400.0, 60.0],      # hugs top margin
        [200.0, 1130.0, 400.0, 1190.0], # hugs bottom margin
    ):
        assert evaluate_text_free_suggestion(
            bubble_type="unknown",
            source_class="text_free",
            is_ignored=False,
            suggestion_dismissed=False,
            ocr_text="Normally valid sentence here.",
            ocr_confidence=0.97,
            ocr_status="valid",
            bbox=edge_box,
            crop_boxes=[edge_box],
            page_width=800,
            page_height=1200,
            settings=settings,
        ) is None

    # Webtoon cap on edge margin: middle/panel-1 at y=150 on 800x10500 MUST NOT fail top-edge check
    assert evaluate_text_free_suggestion(
        bubble_type="unknown",
        source_class="text_free",
        is_ignored=False,
        suggestion_dismissed=False,
        ocr_text="Early caption in tall webtoon strip.",
        ocr_confidence=0.95,
        ocr_status="valid",
        bbox=[120.0, 150.0, 420.0, 210.0],
        crop_boxes=[[120.0, 150.0, 420.0, 210.0]],
        page_width=800,
        page_height=10500,
        settings=settings,
    ) is not None

    # Negative 5: Credit / chapter numbers / URL / custom exclude pattern
    for excl_text in (
        "https://scans.example.org/read",
        "www.manga-demo.com",
        "Translated by TeamAlpha",
        "Chapter 42",
        "Chương 18",
        "第270話",
        "- 12 -",
        "© Publisher 2026",
    ):
        assert evaluate_text_free_suggestion(
            bubble_type="unknown",
            source_class="text_free",
            is_ignored=False,
            suggestion_dismissed=False,
            ocr_text=excl_text,
            ocr_confidence=0.99,
            ocr_status="valid",
            bbox=common_box,
            crop_boxes=[common_box],
            page_width=800,
            page_height=1200,
            settings=settings,
        ) is None, f"Should exclude credit/chapter/url text: {excl_text}"


def test_m3b_api_suggestions_bulk_type_ignore_and_inpaint_invalidation(
    client: TestClient,
    db_session: Session,
    temp_storage: FileStore,
    monkeypatch,
):
    import app.pipeline.orchestrator as orch

    monkeypatch.setattr(orch, "FileStore", lambda root=None: temp_storage)
    page = _create_page_and_upload(client)
    page_id = page["id"]

    # Create a speech bubble and run M3a inpaint -> produces active v1 asset
    b_speech = client.post(
        f"/api/v1/pages/{page_id}/bubbles",
        json={"geometry": {"bbox": [120, 120, 320, 260]}, "bubble_type": "speech", "reading_order": 1},
    ).json()
    j1 = client.post(f"/api/v1/pages/{page_id}/inpaint", json={}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j1["id"]
    assert process_claimed_job(j1["id"]) is True
    assert client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()["status"] == "active"

    # Insert synthetic text_free regions via DB
    b_en = _add_synthetic_text_free_bubble(
        db_session,
        page_id,
        order=2,
        bbox=[180.0, 360.0, 420.0, 440.0],
        text="Meanwhile, something changed nearby.",
        ocr_conf=0.95,
    )
    b_cjk = _add_synthetic_text_free_bubble(
        db_session,
        page_id,
        order=3,
        bbox=[200.0, 480.0, 380.0, 580.0],
        text="あの日の約束を覚えている。",
        ocr_conf=0.96,
        lang="ja",
    )
    b_url = _add_synthetic_text_free_bubble(
        db_session,
        page_id,
        order=4,
        bbox=[180.0, 620.0, 440.0, 680.0],
        text="Read more at https://example.org",
        ocr_conf=0.98,
    )
    b_edge = _add_synthetic_text_free_bubble(
        db_session,
        page_id,
        order=5,
        bbox=[220.0, 1170.0, 440.0, 1196.0],
        text="Bottom margin note text here.",
        ocr_conf=0.97,
    )
    b_ignored = _add_synthetic_text_free_bubble(
        db_session,
        page_id,
        order=6,
        bbox=[180.0, 720.0, 420.0, 800.0],
        text="Ignored valid looking narration.",
        ocr_conf=0.97,
        is_ignored=True,
    )

    listing = client.get(f"/api/v1/pages/{page_id}/bubbles").json()
    assert listing["suggested_count"] == 2
    by_id = {b["id"]: b for b in listing["bubbles"]}

    # Suggestion is non-destructive: types remain 'unknown' until user explicitly accepts
    assert by_id[b_en]["bubble_type"] == "unknown"
    assert by_id[b_en]["suggested_type"] == "narration"
    assert by_id[b_en]["suggestion_label"] == "Có thể là lời dẫn/thoại"
    assert by_id[b_cjk]["suggested_type"] == "narration"
    assert by_id[b_url]["suggested_type"] is None
    assert by_id[b_edge]["suggested_type"] is None
    assert by_id[b_ignored]["suggested_type"] is None

    # Dismiss b_en suggestion -> persists, hides badge, does NOT change type or invalidate inpainting!
    dismiss_res = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/suggestions",
        json={"action": "dismiss", "bubble_ids": [b_en]},
    )
    assert dismiss_res.status_code == 200
    dismissed_data = dismiss_res.json()
    d_by_id = {b["id"]: b for b in dismissed_data["bubbles"]}
    assert d_by_id[b_en]["bubble_type"] == "unknown"
    assert d_by_id[b_en]["suggested_type"] is None
    assert d_by_id[b_en]["suggestion_dismissed"] is True
    assert dismissed_data["suggested_count"] == 1
    assert client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()["invalidated"] is False

    # Accept all remaining suggestions (only b_cjk qualifies) -> changes type to narration & invalidates inpaint!
    accept_res = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/suggestions",
        json={"action": "accept"},
    )
    assert accept_res.status_code == 200
    a_by_id = {b["id"]: b for b in accept_res.json()["bubbles"]}
    assert accept_res.json()["suggested_count"] == 0
    assert a_by_id[b_cjk]["bubble_type"] == "narration"
    assert a_by_id[b_cjk]["geometry"]["source_class"] == "manual_reclassified"
    assert a_by_id[b_cjk]["suggested_type"] is None
    assert a_by_id[b_en]["bubble_type"] == "unknown"  # stayed dismissed
    assert a_by_id[b_ignored]["bubble_type"] == "unknown"

    info_after_accept = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info_after_accept["status"] == "invalidated"
    assert info_after_accept["invalidated"] is True

    # Re-run inpaint -> active v2
    j2 = client.post(f"/api/v1/pages/{page_id}/inpaint", json={"force": True}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j2["id"]
    assert process_claimed_job(j2["id"]) is True
    assert client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()["status"] == "active"

    # Bulk update type targeting [b_url, b_edge, b_ignored] -> MUST skip b_ignored and invalidate inpaint!
    bulk_res = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/batch-type",
        json={"bubble_ids": [b_url, b_edge, b_ignored], "bubble_type": "sfx"},
    )
    assert bulk_res.status_code == 200
    bulk_by_id = {b["id"]: b for b in bulk_res.json()["bubbles"]}
    assert bulk_by_id[b_url]["bubble_type"] == "sfx"
    assert bulk_by_id[b_edge]["bubble_type"] == "sfx"
    assert bulk_by_id[b_ignored]["bubble_type"] == "unknown"  # skipped because is_ignored=True!

    info_after_bulk = client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()
    assert info_after_bulk["status"] == "invalidated"
    assert info_after_bulk["invalidated"] is True

    # Bulk update targeting ONLY an ignored bubble must keep type unchanged cleanly
    ign_only = client.patch(
        f"/api/v1/pages/{page_id}/bubbles/batch-type",
        json={"bubble_ids": [b_ignored], "bubble_type": "speech"},
    )
    assert ign_only.status_code == 200
    ign_map = {b["id"]: b for b in ign_only.json()["bubbles"]}
    assert ign_map[b_ignored]["bubble_type"] == "unknown"

    # Single bubble type change via PUT /bubbles/{id} also keeps invalidation intact
    j3 = client.post(f"/api/v1/pages/{page_id}/inpaint", json={"force": True}).json()
    assert claim_next_pending_job(db_session, job_types=("inpaint_page",)) == j3["id"]
    assert process_claimed_job(j3["id"]) is True
    assert client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()["status"] == "active"
    client.put(f"/api/v1/bubbles/{b_speech['id']}", json={"bubble_type": "narration"})
    assert client.get(f"/api/v1/pages/{page_id}/inpaint/info").json()["invalidated"] is True

