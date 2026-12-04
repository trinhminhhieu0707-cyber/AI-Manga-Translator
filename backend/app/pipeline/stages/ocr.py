"""OCR stage: crop ordered text regions per bubble, recognize via OCRProvider, infer language."""

from __future__ import annotations

import json
from typing import List
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.core.logging import get_logger
from app.engines.language_detect import infer_page_language_from_ocr
from app.models.base import utc_now
from app.models.bubble import Bubble
from app.models.ocr_result import OCRResult
from app.models.page import Page
from app.pipeline.pipeline_context import PipelineContext, sha256_json
from app.pipeline.stages.base import is_stage_cache_hit, record_stage_run
from app.providers.base import OCRProvider
from app.services.bubble_service import sync_bubble_review_state

logger = get_logger("pipeline.stages.ocr")


def _crop_box(image: Image.Image, box: List[float]) -> Image.Image:
    x1 = max(0, int(round(box[0])))
    y1 = max(0, int(round(box[1])))
    x2 = min(image.width, int(round(box[2])))
    y2 = min(image.height, int(round(box[3])))
    if x2 <= x1 or y2 <= y1:
        # Degenerate box fallback 1x1
        return image.crop((0, 0, min(1, image.width), min(1, image.height))).convert("RGB")
    return image.crop((x1, y1, x2, y2)).convert("RGB")


def run_ocr_stage(
    db: Session,
    ctx: PipelineContext,
    settings: Settings,
    provider: OCRProvider,
) -> None:
    started_at = utc_now()
    bubbles = list(
        db.scalars(
            select(Bubble)
            .options(selectinload(Bubble.ocr_results))
            .where(Bubble.page_id == ctx.page_id)
            .order_by(Bubble.reading_order.asc(), Bubble.created_at.asc())
        ).all()
    )

    geom_signature = [
        {
            "id": b.id,
            "bbox": b.geometry.get("bbox"),
            "text_regions": b.geometry.get("text_regions"),
        }
        for b in bubbles
    ]
    input_hash = sha256_json(
        {
            "page_checksum": ctx.page_checksum,
            "bubbles": geom_signature,
            "provider": provider.name,
            "provider_version": provider.version,
            "source_language": ctx.source_language,
        }
    )
    ctx.stage_hashes["ocr"] = input_hash

    def _has_valid_current_ocr(b: Bubble) -> bool:
        cur = next((o for o in reversed(b.ocr_results) if o.is_current), None)
        return cur is not None and cur.status == "valid"

    all_valid = all(_has_valid_current_ocr(b) for b in bubbles)
    cached = (
        None
        if ctx.force or not all_valid
        else is_stage_cache_hit(
            db,
            page_id=ctx.page_id,
            stage_name="ocr",
            input_hash=input_hash,
            provider=provider.name,
            provider_version=provider.version,
        )
    )

    if cached:
        ctx.stage_statuses["ocr"] = "cached"
        record_stage_run(
            db=db,
            job_id=ctx.job_id,
            page_id=ctx.page_id,
            stage_name="ocr",
            status="cached",
            input_hash=input_hash,
            provider=provider.name,
            provider_version=provider.version,
            output_ref=cached.output_ref,
            started_at=started_at,
        )
        logger.info(f"[CACHE HIT] Page {ctx.page_id}: OCR skipped ({len(bubbles)} bubbles)")
        return

    if ctx.image is None:
        with Image.open(ctx.image_path) as raw_img:
            ctx.image = raw_img.convert("RGB")

    lang_hint = "ja" if ctx.source_language == "auto" else ctx.source_language
    processed_count = 0
    skipped_manual = 0
    all_texts: List[str] = []

    for bubble in bubbles:
        cur_ocr = next((o for o in reversed(bubble.ocr_results) if o.is_current), None)
        # Never overwrite valid manual edits when preserve_manual=True
        if ctx.preserve_manual and cur_ocr and cur_ocr.is_manual_edit and cur_ocr.status == "valid":
            skipped_manual += 1
            all_texts.append(cur_ocr.source_text)
            continue

        # On partial invalidation (e.g. only 1 bubble resized without force=True), skip untouched valid OCRs
        if (
            not ctx.force
            and cur_ocr
            and cur_ocr.status == "valid"
            and cur_ocr.provider == provider.name
            and cur_ocr.detected_language == lang_hint
        ):
            all_texts.append(cur_ocr.source_text)
            continue

        regions = bubble.geometry.get("text_regions") or [bubble.geometry["bbox"]]
        texts: List[str] = []
        confs: List[float] = []
        orientations: List[str] = []

        for reg_box in regions:
            crop = _crop_box(ctx.image, reg_box)
            try:
                res = provider.recognize(crop, lang_hint=lang_hint)
            finally:
                crop.close()
            if res.text:
                texts.append(res.text)
            confs.append(res.confidence)
            orientations.append(res.orientation)

        joined_text = "\n".join(texts).strip()
        avg_conf = sum(confs) / len(confs) if confs else 0.0
        hint_orient = bubble.geometry.get("orientation_hint")
        orientation = hint_orient if hint_orient in ("vertical", "horizontal") else (
            orientations[0] if orientations else "unknown"
        )

        # Mark previous current OCR results as non-current (preserve full history)
        db.execute(
            update(OCRResult)
            .where(OCRResult.bubble_id == bubble.id, OCRResult.is_current == True)  # noqa: E712
            .values(is_current=False)
        )

        ocr_rec = OCRResult(
            bubble_id=bubble.id,
            provider=provider.name,
            provider_version=provider.version,
            source_text=joined_text,
            detected_language=lang_hint,
            confidence=avg_conf,
            orientation=orientation,
            is_manual_edit=False,
            is_current=True,
            status="valid",
        )
        db.add(ocr_rec)
        sync_bubble_review_state(
            bubble,
            settings,
            ocr_result=ocr_rec,
            force_unreviewed=True,
        )
        bubble.updated_at = utc_now()

        all_texts.append(joined_text)
        processed_count += 1

    lang_res = infer_page_language_from_ocr(all_texts, configured_source_language=ctx.source_language)
    ctx.detected_source_language = lang_res.detected_language
    if lang_res.warning:
        ctx.warnings.append(lang_res.warning)

    page = db.get(Page, ctx.page_id)
    if page:
        page.detected_source_language = lang_res.detected_language

    # If auto-detect suspected non-Japanese script, flag bubbles for review
    if ctx.source_language == "auto" and not lang_res.supported_in_m2:
        for bubble in bubbles:
            if not bubble.is_manual:
                bubble.status = "needs_review"

    output_ref = json.dumps(
        {
            "processed_bubbles": processed_count,
            "skipped_manual": skipped_manual,
            "detected_source_language": lang_res.detected_language,
            "warnings": ctx.warnings,
        },
        ensure_ascii=False,
    )
    ctx.stage_statuses["ocr"] = "completed"
    record_stage_run(
        db=db,
        job_id=ctx.job_id,
        page_id=ctx.page_id,
        stage_name="ocr",
        status="completed",
        input_hash=input_hash,
        provider=provider.name,
        provider_version=provider.version,
        output_ref=output_ref,
        started_at=started_at,
    )
    logger.info(
        f"[STAGE] Page {ctx.page_id}: OCR complete "
        f"(processed={processed_count}, skipped_manual={skipped_manual}, lang={lang_res.detected_language})"
    )
