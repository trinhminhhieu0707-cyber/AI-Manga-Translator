"""
M4 Translation Service:
- Provider config & one-way OS Keyring key management
- Glossary & Translation Memory (TM) CRUD + CSV import/export
- Context assembly, dry-run payload generation, input_hash cache, batching, retry loop
- Stale invalidation (never deletes or overwrites manual edits)
- Chapter cost/token estimation
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.core.exceptions import FileValidationError, NotFoundError
from app.core.logging import get_logger
from app.core.secrets import SecretStoreError, get_secret_store
from app.engines.review_flags import is_punctuation_only_text, resolve_bubble_review_state
from app.engines.translation_engine import (
    ContextPagePair,
    GlossaryItem,
    PageBubbleForTranslation,
    TMItem,
    ValidatedBubbleOutput,
    build_system_instruction,
    build_user_prompt_and_trim,
    compute_translation_input_hash,
    estimate_text_tokens,
    filter_glossary_for_texts,
    filter_tm_for_texts,
    validate_translation_batch,
)
from app.models.bubble import Bubble
from app.models.chapter import Chapter
from app.models.glossary import GlossaryEntry, TranslationMemory
from app.models.page import Page
from app.models.processing_run import ProcessingRun
from app.models.project import Project
from app.models.provider_config import ProviderConfig
from app.models.translation import Translation
from app.providers.base import (
    TranslationBubbleInput,
    TranslationProviderError,
    TranslationRequest,
)
from app.providers.registry import ProviderRegistry
from app.schemas.translation import (
    ChapterTranslateEstimateResponse,
    GlossaryEntryCreate,
    GlossaryEntryResponse,
    GlossaryEntryUpdate,
    GlossaryImportResponse,
    PageTranslationsResponse,
    TranslatePageRequest,
    TranslationBubbleItemResponse,
    TranslationDryRunResponse,
    TranslationProviderKeySaveRequest,
    TranslationProviderKeySaveResponse,
    TranslationProviderStatusItem,
    TranslationProvidersResponse,
    TranslationReviewBatchRequest,
    TranslationReviewBatchResponse,
    TranslationSettingsResponse,
    TranslationSettingsUpdate,
    TranslationUpdateRequest,
    TranslationWarningItem,
)

logger = get_logger("services.translation")

PRIVACY_NOTICE_GEMINI = (
    "Chỉ văn bản truyện (chữ OCR, bảng thuật ngữ và ghi chú xưng hô) được gửi tới Google Gemini API; "
    "ảnh trang truyện không bao giờ rời khỏi máy. "
    "Nếu dùng gói miễn phí của Google, nội dung gửi lên có thể được dùng để cải thiện sản phẩm; "
    "gói trả phí thì không."
)

# Model pricing per 1M tokens (USD) for estimates
MODEL_PRICING_PER_1M: Dict[str, Tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.8-flash": (0.75, 3.75),
}


def _estimate_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    settings: Settings,
) -> float:
    in_price, out_price = MODEL_PRICING_PER_1M.get(
        model_name,
        (
            settings.TRANSLATION_DEFAULT_PRICING_INPUT_PER_1M,
            settings.TRANSLATION_DEFAULT_PRICING_OUTPUT_PER_1M,
        ),
    )
    return round((input_tokens / 1_000_000.0) * in_price + (output_tokens / 1_000_000.0) * out_price, 6)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_or_create_provider_config(
    db: Session,
    settings: Settings,
    provider_name: str = "gemini",
) -> ProviderConfig:
    cfg = db.scalar(select(ProviderConfig).where(ProviderConfig.provider_name == provider_name))
    if cfg is not None:
        return cfg
    default_model = (
        settings.TRANSLATION_DEFAULT_MODEL_GEMINI if provider_name == "gemini" else provider_name
    )
    cfg = ProviderConfig(
        provider_name=provider_name,
        model_name=default_model,
        secret_reference=f"{provider_name}_api_key",
        is_enabled=(provider_name == "gemini"),
    )
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg


def list_translation_provider_statuses(
    db: Session,
    settings: Settings,
    registry: ProviderRegistry,
) -> TranslationProvidersResponse:
    items: List[TranslationProviderStatusItem] = []
    for prov in registry.list_translation_providers():
        cfg = get_or_create_provider_config(db, settings, prov.name)
        health = prov.healthcheck()
        details = health.details or {}
        models = prov.list_models() if prov.status == "IMPLEMENTED" else []
        if cfg.model_name and cfg.model_name not in models and prov.status == "IMPLEMENTED":
            models = [cfg.model_name] + models
        notice = (
            PRIVACY_NOTICE_GEMINI
            if prov.name == "gemini"
            else "Chỉ văn bản truyện được gửi tới nhà cung cấp khi được hỗ trợ."
        )
        items.append(
            TranslationProviderStatusItem(
                name=prov.name,
                status=prov.status,
                model_name=cfg.model_name,
                available_models=models,
                key_configured=bool(details.get("key_configured", False)),
                keyring_available=bool(details.get("keyring_available", False)),
                healthy=health.healthy,
                message=health.message,
                privacy_acknowledged_at=cfg.privacy_acknowledged_at,
                privacy_notice=notice,
            )
        )
    return TranslationProvidersResponse(
        default_provider=registry.default_translation_name or settings.TRANSLATION_PROVIDER,
        providers=items,
    )


def save_translation_provider_key_and_config(
    db: Session,
    settings: Settings,
    registry: ProviderRegistry,
    req: TranslationProviderKeySaveRequest,
) -> TranslationProviderKeySaveResponse:
    prov = registry.get_translation(req.provider)
    if prov.status != "IMPLEMENTED":
        raise FileValidationError(f"Nhà cung cấp '{req.provider}' chưa được hỗ trợ.")

    cfg = get_or_create_provider_config(db, settings, req.provider)
    store = get_secret_store(settings.TRANSLATION_KEYRING_SERVICE)

    if req.api_key is not None:
        try:
            store.set_secret(cfg.secret_reference, req.api_key)
        except SecretStoreError as exc:
            raise FileValidationError(str(exc)) from exc

    if req.model_name is not None:
        cfg.model_name = req.model_name.strip()

    if req.acknowledge_privacy is True and cfg.privacy_acknowledged_at is None:
        cfg.privacy_acknowledged_at = _utc_now()

    db.commit()
    db.refresh(cfg)

    key_configured = store.has_secret(cfg.secret_reference)
    conn_ok: Optional[bool] = None
    msg = "Đã lưu cấu hình dịch thuật."
    if req.test_connection:
        conn_ok, msg = prov.test_connection(cfg.model_name)
    elif req.api_key is not None:
        msg = "Đã lưu khóa API vào keyring hệ điều hành."

    return TranslationProviderKeySaveResponse(
        provider=req.provider,
        model_name=cfg.model_name,
        key_configured=key_configured,
        connection_ok=conn_ok,
        message=msg,
        privacy_acknowledged_at=cfg.privacy_acknowledged_at,
    )


# ---------------------------------------------------------------------------
# Glossary CRUD + CSV
# ---------------------------------------------------------------------------

def _to_glossary_resp(entry: GlossaryEntry) -> GlossaryEntryResponse:
    return GlossaryEntryResponse(
        id=entry.id,
        project_id=entry.project_id,
        source_term=entry.source_term,
        target_term=entry.target_term,
        category=entry.category,
        is_locked=entry.is_locked,
        notes=entry.notes,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


def list_glossary(db: Session, project_id: str, search: Optional[str] = None) -> List[GlossaryEntryResponse]:
    stmt = select(GlossaryEntry).where(GlossaryEntry.project_id == project_id)
    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(
            (GlossaryEntry.source_term.ilike(q)) | (GlossaryEntry.target_term.ilike(q))
        )
    stmt = stmt.order_by(GlossaryEntry.is_locked.desc(), GlossaryEntry.source_term.asc())
    return [_to_glossary_resp(e) for e in db.scalars(stmt).all()]


def create_glossary_entry(db: Session, project_id: str, req: GlossaryEntryCreate) -> GlossaryEntryResponse:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("Project", project_id)
    existing = db.scalar(
        select(GlossaryEntry).where(
            GlossaryEntry.project_id == project_id,
            GlossaryEntry.source_term == req.source_term.strip(),
        )
    )
    if existing:
        raise FileValidationError(f"Thuật ngữ '{req.source_term.strip()}' đã tồn tại trong glossary.")

    entry = GlossaryEntry(
        project_id=project_id,
        source_term=req.source_term.strip(),
        target_term=req.target_term.strip(),
        category=req.category,
        is_locked=req.is_locked,
        notes=req.notes.strip() if req.notes else None,
    )
    db.add(entry)
    db.flush()
    if entry.is_locked:
        mark_project_translations_stale(db, project_id, term_filter=entry.source_term)
    db.commit()
    db.refresh(entry)
    return _to_glossary_resp(entry)


def update_glossary_entry(db: Session, glossary_id: str, req: GlossaryEntryUpdate) -> GlossaryEntryResponse:
    entry = db.get(GlossaryEntry, glossary_id)
    if not entry:
        raise NotFoundError("GlossaryEntry", glossary_id)

    old_term = entry.source_term
    was_locked = entry.is_locked

    if req.source_term is not None:
        entry.source_term = req.source_term.strip()
    if req.target_term is not None:
        entry.target_term = req.target_term.strip()
    if req.category is not None:
        entry.category = req.category
    if req.is_locked is not None:
        entry.is_locked = req.is_locked
    if req.notes is not None:
        entry.notes = req.notes.strip() or None

    if was_locked or entry.is_locked:
        mark_project_translations_stale(db, entry.project_id, term_filter=old_term)
        if entry.source_term != old_term:
            mark_project_translations_stale(db, entry.project_id, term_filter=entry.source_term)

    db.commit()
    db.refresh(entry)
    return _to_glossary_resp(entry)


def delete_glossary_entry(db: Session, glossary_id: str) -> None:
    entry = db.get(GlossaryEntry, glossary_id)
    if not entry:
        raise NotFoundError("GlossaryEntry", glossary_id)
    project_id = entry.project_id
    term = entry.source_term
    was_locked = entry.is_locked
    db.delete(entry)
    db.flush()
    if was_locked:
        mark_project_translations_stale(db, project_id, term_filter=term)
    db.commit()


def import_glossary_csv(db: Session, project_id: str, csv_text: str) -> GlossaryImportResponse:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("Project", project_id)
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    created = 0
    updated = 0
    skipped = 0
    for row in reader:
        src = (row.get("source_term") or row.get("source") or "").strip()
        tgt = (row.get("target_term") or row.get("target") or "").strip()
        if not src or not tgt:
            skipped += 1
            continue
        cat = (row.get("category") or "term").strip().lower()
        if cat not in ("character", "term", "sfx", "other"):
            cat = "term"
        locked_raw = (row.get("is_locked") or "false").strip().lower()
        is_locked = locked_raw in ("1", "true", "yes", "y")
        notes = (row.get("notes") or "").strip() or None

        existing = db.scalar(
            select(GlossaryEntry).where(
                GlossaryEntry.project_id == project_id,
                GlossaryEntry.source_term == src,
            )
        )
        if existing:
            existing.target_term = tgt
            existing.category = cat
            existing.is_locked = is_locked
            existing.notes = notes
            updated += 1
        else:
            db.add(
                GlossaryEntry(
                    project_id=project_id,
                    source_term=src,
                    target_term=tgt,
                    category=cat,
                    is_locked=is_locked,
                    notes=notes,
                )
            )
            created += 1
    db.commit()
    return GlossaryImportResponse(created=created, updated=updated, skipped=skipped)


def export_glossary_csv(db: Session, project_id: str) -> str:
    entries = list_glossary(db, project_id)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["source_term", "target_term", "category", "is_locked", "notes"])
    for e in entries:
        writer.writerow([e.source_term, e.target_term, e.category, "true" if e.is_locked else "false", e.notes or ""])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Project translation settings & invalidation
# ---------------------------------------------------------------------------

def get_translation_settings(db: Session, project_id: str) -> TranslationSettingsResponse:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("Project", project_id)
    return TranslationSettingsResponse(
        project_id=proj.id,
        source_language=proj.source_language,
        target_language=proj.target_language,
        character_notes=proj.character_notes,
        translation_style=proj.translation_style,
        context_window_pages=proj.context_window_pages,
    )


def update_translation_settings(
    db: Session,
    project_id: str,
    req: TranslationSettingsUpdate,
) -> TranslationSettingsResponse:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("Project", project_id)

    notes_changed = False
    if req.character_notes is not None and req.character_notes != proj.character_notes:
        proj.character_notes = req.character_notes
        notes_changed = True
    if req.translation_style is not None:
        proj.translation_style = req.translation_style.strip()
    if req.context_window_pages is not None:
        proj.context_window_pages = req.context_window_pages

    if notes_changed:
        mark_project_translations_stale(db, project_id)

    db.commit()
    db.refresh(proj)
    return get_translation_settings(db, project_id)


def mark_bubble_translations_stale(db: Session, bubble_id: str) -> int:
    rows = list(
        db.scalars(
            select(Translation).where(
                Translation.bubble_id == bubble_id,
                Translation.is_current == True,  # noqa: E712
                Translation.status != "stale",
            )
        ).all()
    )
    for r in rows:
        r.status = "stale"
    return len(rows)


def mark_page_translations_stale(db: Session, page_id: str) -> int:
    bubble_ids = list(db.scalars(select(Bubble.id).where(Bubble.page_id == page_id)).all())
    if not bubble_ids:
        return 0
    rows = list(
        db.scalars(
            select(Translation).where(
                Translation.bubble_id.in_(bubble_ids),
                Translation.is_current == True,  # noqa: E712
                Translation.status != "stale",
            )
        ).all()
    )
    for r in rows:
        r.status = "stale"
    return len(rows)


def mark_project_translations_stale(
    db: Session,
    project_id: str,
    *,
    term_filter: Optional[str] = None,
) -> int:
    stmt = (
        select(Translation)
        .join(Bubble, Translation.bubble_id == Bubble.id)
        .join(Page, Bubble.page_id == Page.id)
        .join(Chapter, Page.chapter_id == Chapter.id)
        .where(
            Chapter.project_id == project_id,
            Translation.is_current == True,  # noqa: E712
            Translation.status != "stale",
        )
        .options(selectinload(Translation.ocr_result))
    )
    rows = list(db.scalars(stmt).all())
    count = 0
    term_low = term_filter.strip().lower() if term_filter else None
    for tr in rows:
        if term_low:
            src_text = (tr.ocr_result.source_text if tr.ocr_result else "") or ""
            if term_low not in src_text.lower():
                continue
        tr.status = "stale"
        count += 1
    return count


# ---------------------------------------------------------------------------
# Bubble eligibility, page listing, manual edit, and TM upsert
# ---------------------------------------------------------------------------

def _current_ocr(bubble: Bubble):
    ocr_list = list(bubble.ocr_results or [])
    cur = next((o for o in reversed(ocr_list) if o.is_current), None)
    return cur if cur is not None else (ocr_list[-1] if ocr_list else None)


def _current_translation(bubble: Bubble, target_language: str) -> Optional[Translation]:
    tr_list = [t for t in (bubble.translations or []) if t.target_language == target_language]
    cur = next((t for t in reversed(tr_list) if t.is_current), None)
    return cur if cur is not None else (tr_list[-1] if tr_list else None)


def _load_page_with_bubbles(db: Session, page_id: str) -> tuple[Page, Chapter, Project]:
    page = db.scalar(
        select(Page)
        .where(Page.id == page_id)
        .options(
            selectinload(Page.bubbles).selectinload(Bubble.ocr_results),
            selectinload(Page.bubbles).selectinload(Bubble.translations),
            selectinload(Page.chapter).selectinload(Chapter.project),
        )
        .execution_options(populate_existing=True)
    )
    if not page:
        raise NotFoundError("Page", page_id)
    chapter = page.chapter
    project = chapter.project
    return page, chapter, project


def get_page_translations(db: Session, page_id: str, settings: Settings) -> PageTranslationsResponse:
    page, _chapter, project = _load_page_with_bubbles(db, page_id)
    bubbles = sorted(page.bubbles, key=lambda b: (b.reading_order, b.id))

    items: List[TranslationBubbleItemResponse] = []
    stale_count = 0
    untranslated_count = 0

    for b in bubbles:
        cur_ocr = _current_ocr(b)
        src_text = (cur_ocr.source_text if cur_ocr else "") or ""
        ocr_valid = cur_ocr is not None and cur_ocr.status != "invalidated" and bool(src_text.strip())
        is_punct = bool(
            ocr_valid
            and is_punctuation_only_text(src_text, punctuation_chars=settings.OCR_PUNCTUATION_ONLY_CHARS)
        )

        ocr_low = False
        if cur_ocr is not None and ocr_valid and not is_punct:
            geom = b.geometry or {}
            crop_boxes = geom.get("text_regions") or ([geom["bbox"]] if "bbox" in geom else None)
            _nr, reasons, _ip = resolve_bubble_review_state(
                bubble_type=b.bubble_type,
                bubble_status=b.status,
                source_class=geom.get("source_class"),
                det_confidence=float(b.confidence or 0.0),
                is_manual_bubble=b.is_manual,
                ocr_text=src_text,
                ocr_confidence=cur_ocr.confidence,
                ocr_is_manual_edit=cur_ocr.is_manual_edit,
                ocr_status=cur_ocr.status,
                low_det_threshold=settings.LOW_DETECTION_SCORE_THRESHOLD,
                low_ocr_threshold=settings.resolve_low_ocr_threshold(cur_ocr.provider),
                crop_boxes=crop_boxes,
                punctuation_chars=settings.OCR_PUNCTUATION_ONLY_CHARS,
                ocr_provider=cur_ocr.provider,
            )
            ocr_low = "ocr_low" in reasons or "ocr_suspect" in reasons

        cur_tr = _current_translation(b, project.target_language)

        if b.is_ignored:
            status = "ignored"
            tr_text = cur_tr.translated_text if cur_tr else None
        elif is_punct:
            status = "punctuation_passthrough"
            tr_text = src_text
        elif cur_tr is not None:
            status = cur_tr.status
            if cur_ocr is None or cur_ocr.status == "invalidated" or (cur_tr.ocr_result_id and cur_ocr.id != cur_tr.ocr_result_id):
                status = "stale"
            tr_text = cur_tr.translated_text
        else:
            status = "untranslated"
            tr_text = None
            if ocr_valid:
                untranslated_count += 1

        if status == "stale":
            stale_count += 1

        raw_warnings = (cur_tr.warnings if cur_tr and cur_tr.warnings else [])
        warnings = [
            TranslationWarningItem(code=str(w.get("code", "warning")), message=str(w.get("message", "")))
            for w in raw_warnings
            if isinstance(w, dict)
        ]

        items.append(
            TranslationBubbleItemResponse(
                bubble_id=b.id,
                reading_order=b.reading_order,
                bubble_type=b.bubble_type,
                is_ignored=b.is_ignored,
                is_punctuation_only=is_punct,
                ocr_result_id=cur_ocr.id if cur_ocr else None,
                source_text=src_text,
                ocr_low_confidence=ocr_low,
                translation_id=cur_tr.id if cur_tr else None,
                translated_text=tr_text,
                status=status,
                provider=cur_tr.provider if cur_tr else None,
                model_name=cur_tr.model_name if cur_tr else None,
                prompt_version=cur_tr.prompt_version if cur_tr else None,
                is_manual_edit=bool(cur_tr.is_manual_edit) if cur_tr else False,
                warnings=warnings,
                input_tokens=cur_tr.input_tokens if cur_tr else None,
                output_tokens=cur_tr.output_tokens if cur_tr else None,
                updated_at=cur_tr.updated_at if cur_tr else None,
            )
        )

    return PageTranslationsResponse(
        page_id=page.id,
        target_language=project.target_language,
        has_stale=(stale_count > 0),
        stale_count=stale_count,
        untranslated_count=untranslated_count,
        items=items,
    )


def _upsert_tm_from_translation(db: Session, tr: Translation, bubble: Bubble, project: Project) -> bool:
    cur_ocr = _current_ocr(bubble)
    src_text = (cur_ocr.source_text if cur_ocr else "") or ""
    if not src_text.strip() or not tr.translated_text.strip():
        return False
    existing = db.scalar(
        select(TranslationMemory).where(
            TranslationMemory.project_id == project.id,
            TranslationMemory.source_language == project.source_language,
            TranslationMemory.target_language == project.target_language,
            TranslationMemory.source_text == src_text.strip(),
        )
    )
    if existing:
        existing.translated_text = tr.translated_text.strip()
        existing.confirmed_by_user = True
        existing.usage_count += 1
        return True
    db.add(
        TranslationMemory(
            project_id=project.id,
            source_language=project.source_language,
            target_language=project.target_language,
            source_text=src_text.strip(),
            translated_text=tr.translated_text.strip(),
            confirmed_by_user=True,
            usage_count=1,
        )
    )
    return True


def update_translation_manual(
    db: Session,
    translation_id: str,
    req: TranslationUpdateRequest,
    settings: Settings,
) -> TranslationBubbleItemResponse:
    tr = db.scalar(
        select(Translation)
        .where(Translation.id == translation_id)
        .options(
            selectinload(Translation.bubble).selectinload(Bubble.ocr_results),
            selectinload(Translation.bubble).selectinload(Bubble.page).selectinload(Page.chapter).selectinload(Chapter.project),
        )
    )
    if not tr:
        raise NotFoundError("Translation", translation_id)

    tr.translated_text = req.translated_text.strip()
    tr.is_manual_edit = True
    tr.status = req.status or "reviewed"
    _upsert_tm_from_translation(db, tr, tr.bubble, tr.bubble.page.chapter.project)
    db.commit()

    page_resp = get_page_translations(db, tr.bubble.page_id, settings)
    for item in page_resp.items:
        if item.bubble_id == tr.bubble_id:
            return item
    raise NotFoundError("Translation", translation_id)


def review_page_translations_batch(
    db: Session,
    page_id: str,
    req: TranslationReviewBatchRequest,
) -> TranslationReviewBatchResponse:
    page, _chapter, project = _load_page_with_bubbles(db, page_id)
    target_ids = set(req.translation_ids) if req.translation_ids else None
    updated = 0
    tm_updated = 0
    for b in page.bubbles:
        tr = _current_translation(b, project.target_language)
        if tr is None:
            continue
        if target_ids is not None and tr.id not in target_ids:
            continue
        if tr.status == "stale":
            continue
        tr.status = req.status
        updated += 1
        if _upsert_tm_from_translation(db, tr, b, project):
            tm_updated += 1
    db.commit()
    return TranslationReviewBatchResponse(updated_count=updated, tm_updated_count=tm_updated)


# ---------------------------------------------------------------------------
# Context collection, Dry-run, Chapter estimate, and Sync execution
# ---------------------------------------------------------------------------

def _collect_eligible_bubbles(
    page: Page,
    project: Project,
    settings: Settings,
    *,
    bubble_ids_filter: Optional[Sequence[str]] = None,
) -> List[PageBubbleForTranslation]:
    filter_set = set(bubble_ids_filter) if bubble_ids_filter else None
    bubbles = sorted(page.bubbles, key=lambda b: (b.reading_order, b.id))
    eligible: List[PageBubbleForTranslation] = []
    idx = 0
    pw = max(1.0, float(page.width or 1))
    ph = max(1.0, float(page.height or 1))

    for b in bubbles:
        if b.is_ignored:
            continue
        if filter_set is not None and b.id not in filter_set:
            continue
        cur_ocr = _current_ocr(b)
        if cur_ocr is None or cur_ocr.status == "invalidated":
            continue
        src = (cur_ocr.source_text or "").strip()
        if not src:
            continue
        if is_punctuation_only_text(src, punctuation_chars=settings.OCR_PUNCTUATION_ONLY_CHARS):
            continue

        idx += 1
        geom = b.geometry or {}
        bbox = geom.get("bbox")
        rel_box = None
        if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
            x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
            rel_box = (
                (x1 / pw) * 100.0,
                (y1 / ph) * 100.0,
                max(0.0, (x2 - x1) / pw) * 100.0,
                max(0.0, (y2 - y1) / ph) * 100.0,
            )

        crop_boxes = geom.get("text_regions") or ([bbox] if bbox else None)
        _nr, reasons, _ip = resolve_bubble_review_state(
            bubble_type=b.bubble_type,
            bubble_status=b.status,
            source_class=geom.get("source_class"),
            det_confidence=float(b.confidence or 0.0),
            is_manual_bubble=b.is_manual,
            ocr_text=src,
            ocr_confidence=cur_ocr.confidence,
            ocr_is_manual_edit=cur_ocr.is_manual_edit,
            ocr_status=cur_ocr.status,
            low_det_threshold=settings.LOW_DETECTION_SCORE_THRESHOLD,
            low_ocr_threshold=settings.resolve_low_ocr_threshold(cur_ocr.provider),
            crop_boxes=crop_boxes,
            punctuation_chars=settings.OCR_PUNCTUATION_ONLY_CHARS,
            ocr_provider=cur_ocr.provider,
        )
        cur_tr = _current_translation(b, project.target_language)

        eligible.append(
            PageBubbleForTranslation(
                bubble_id=b.id,
                short_id=f"b{idx}",
                reading_order=b.reading_order,
                bubble_type=b.bubble_type,
                source_text=src,
                ocr_result_id=cur_ocr.id,
                panel_id=b.panel_id,
                rel_box=rel_box,
                ocr_low_confidence=("ocr_low" in reasons or "ocr_suspect" in reasons),
                has_manual_translation=bool(cur_tr and cur_tr.is_manual_edit),
            )
        )
    return eligible


def _collect_previous_pages_context(
    db: Session,
    page: Page,
    project: Project,
    window_pages: int,
) -> tuple[List[ContextPagePair], List[int]]:
    if window_pages <= 0:
        return [], []
    prev_pages = list(
        db.scalars(
            select(Page)
            .where(
                Page.chapter_id == page.chapter_id,
                Page.page_number < page.page_number,
                Page.page_number >= page.page_number - window_pages,
            )
            .options(
                selectinload(Page.bubbles).selectinload(Bubble.ocr_results),
                selectinload(Page.bubbles).selectinload(Bubble.translations),
            )
            .order_by(Page.page_number.asc())
        ).all()
    )
    context_pairs: List[ContextPagePair] = []
    missing_pages: List[int] = []

    for pp in prev_pages:
        pairs: List[Tuple[str, str]] = []
        has_untranslated = False
        for b in sorted(pp.bubbles, key=lambda item: (item.reading_order, item.id)):
            if b.is_ignored:
                continue
            cur_ocr = _current_ocr(b)
            if cur_ocr is None or cur_ocr.status == "invalidated" or not cur_ocr.source_text.strip():
                continue
            cur_tr = _current_translation(b, project.target_language)
            if cur_tr and cur_tr.translated_text.strip() and cur_tr.status != "stale":
                pairs.append((cur_ocr.source_text.strip(), cur_tr.translated_text.strip()))
            else:
                has_untranslated = True
        if pairs:
            context_pairs.append(ContextPagePair(page_number=pp.page_number, pairs=pairs))
        elif has_untranslated:
            missing_pages.append(pp.page_number)
    return context_pairs, missing_pages


def _load_project_glossary_and_tm(
    db: Session,
    project: Project,
) -> tuple[List[GlossaryItem], List[TMItem]]:
    g_rows = list(
        db.scalars(
            select(GlossaryEntry)
            .where(GlossaryEntry.project_id == project.id)
            .order_by(GlossaryEntry.is_locked.desc(), GlossaryEntry.source_term.asc())
        ).all()
    )
    glossary = [
        GlossaryItem(
            id=g.id,
            source_term=g.source_term,
            target_term=g.target_term,
            category=g.category,
            is_locked=g.is_locked,
            notes=g.notes,
        )
        for g in g_rows
    ]
    tm_rows = list(
        db.scalars(
            select(TranslationMemory)
            .where(
                TranslationMemory.project_id == project.id,
                TranslationMemory.source_language == project.source_language,
                TranslationMemory.target_language == project.target_language,
                TranslationMemory.confirmed_by_user == True,  # noqa: E712
            )
            .order_by(TranslationMemory.usage_count.desc())
            .limit(100)
        ).all()
    )
    tm = [TMItem(source_text=t.source_text, translated_text=t.translated_text) for t in tm_rows]
    return glossary, tm


def estimate_chapter_translation(
    db: Session,
    chapter_id: str,
    settings: Settings,
    *,
    provider_name: Optional[str] = None,
    model_name: Optional[str] = None,
) -> ChapterTranslateEstimateResponse:
    chapter = db.scalar(
        select(Chapter)
        .where(Chapter.id == chapter_id)
        .options(
            selectinload(Chapter.project),
            selectinload(Chapter.pages).selectinload(Page.bubbles).selectinload(Bubble.ocr_results),
            selectinload(Chapter.pages).selectinload(Page.bubbles).selectinload(Bubble.translations),
        )
    )
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    project = chapter.project
    prov_name = (provider_name or settings.TRANSLATION_PROVIDER).strip().lower()
    cfg = get_or_create_provider_config(db, settings, prov_name)
    resolved_model = (model_name or cfg.model_name).strip()

    all_glossary, all_tm = _load_project_glossary_and_tm(db, project)
    sys_inst = build_system_instruction(
        source_language=project.source_language,
        target_language=project.target_language,
        translation_style=project.translation_style,
    )

    total_pages = len(chapter.pages)
    eligible_pages = 0
    eligible_bubbles = 0
    est_in = 0
    est_out = 0

    for p in sorted(chapter.pages, key=lambda item: item.page_number):
        bubs = _collect_eligible_bubbles(p, project, settings)
        if not bubs:
            continue
        eligible_pages += 1
        eligible_bubbles += len(bubs)
        texts = [b.source_text for b in bubs]
        g_filtered = filter_glossary_for_texts(all_glossary, texts)
        tm_filtered = filter_tm_for_texts(all_tm, texts)

        batch_size = max(1, settings.TRANSLATION_BATCH_SIZE)
        for start in range(0, len(bubs), batch_size):
            chunk = bubs[start : start + batch_size]
            batch_inputs = [
                TranslationBubbleInput(
                    short_id=b.short_id,
                    reading_order=b.reading_order,
                    bubble_type=b.bubble_type,
                    source_text=b.source_text,
                    panel_id=b.panel_id,
                    rel_box=b.rel_box,
                )
                for b in chunk
            ]
            _, in_tok, _ = build_user_prompt_and_trim(
                system_instruction=sys_inst,
                character_notes=project.character_notes,
                chapter_notes=chapter.translation_notes,
                glossary_items=g_filtered,
                tm_items=tm_filtered,
                prev_pages=[],
                intra_page_done=[],
                batch_items=batch_inputs,
                source_language=project.source_language,
                max_input_tokens=settings.TRANSLATION_MAX_CONTEXT_INPUT_TOKENS,
            )
            est_in += in_tok
            est_out += sum(max(20, estimate_text_tokens(b.source_text) + 18) for b in chunk)

    cost_usd = _estimate_cost_usd(resolved_model, est_in, est_out, settings)
    return ChapterTranslateEstimateResponse(
        chapter_id=chapter.id,
        provider=prov_name,
        model_name=resolved_model,
        total_pages=total_pages,
        eligible_pages=eligible_pages,
        eligible_bubbles=eligible_bubbles,
        estimated_input_tokens=est_in,
        estimated_output_tokens=est_out,
        estimated_cost_usd=cost_usd,
        assumptions=(
            f"Ước lượng trên prompt thực tế (kích thước lô <= {settings.TRANSLATION_BATCH_SIZE}, "
            f"thinking_level={settings.TRANSLATION_THINKING_LEVEL}); chưa tính ngữ cảnh {project.context_window_pages} trang trước "
            "và retry nếu có."
        ),
    )


def translate_page_sync(
    db: Session,
    page_id: str,
    settings: Settings,
    registry: ProviderRegistry,
    req: Optional[TranslatePageRequest] = None,
    *,
    job_id: Optional[str] = None,
) -> Dict[str, Any]:
    req = req or TranslatePageRequest()
    page, chapter, project = _load_page_with_bubbles(db, page_id)

    prov_name = (req.provider or settings.TRANSLATION_PROVIDER).strip().lower()
    prov = registry.get_translation(prov_name)
    cfg = get_or_create_provider_config(db, settings, prov_name)
    model_name = (req.model_name or cfg.model_name).strip()
    chapter_notes = req.chapter_notes if req.chapter_notes is not None else chapter.translation_notes

    all_eligible = _collect_eligible_bubbles(page, project, settings, bubble_ids_filter=req.bubble_ids)
    # Respect manual edits unless explicitly requested to overwrite
    if not req.overwrite_manual:
        target_bubbles = [b for b in all_eligible if not b.has_manual_translation]
    else:
        target_bubbles = list(all_eligible)

    all_glossary, all_tm = _load_project_glossary_and_tm(db, project)
    texts = [b.source_text for b in target_bubbles]
    glossary_filtered = filter_glossary_for_texts(all_glossary, texts)
    tm_filtered = filter_tm_for_texts(all_tm, texts)
    prev_pages, missing_prev_pages = _collect_previous_pages_context(
        db, page, project, project.context_window_pages
    )

    sys_inst = build_system_instruction(
        source_language=project.source_language,
        target_language=project.target_language,
        translation_style=project.translation_style,
    )

    # Dry-run: build exact batches and return without calling external API or writing DB
    if req.dry_run:
        batches_out: List[Dict[str, Any]] = []
        est_in_total = 0
        est_out_total = 0
        batch_size = max(1, settings.TRANSLATION_BATCH_SIZE)
        for start in range(0, len(target_bubbles), batch_size):
            chunk = target_bubbles[start : start + batch_size]
            batch_inputs = [
                TranslationBubbleInput(
                    short_id=b.short_id,
                    reading_order=b.reading_order,
                    bubble_type=b.bubble_type,
                    source_text=b.source_text,
                    panel_id=b.panel_id,
                    rel_box=b.rel_box,
                )
                for b in chunk
            ]
            user_prompt, in_tok, meta = build_user_prompt_and_trim(
                system_instruction=sys_inst,
                character_notes=project.character_notes,
                chapter_notes=chapter_notes,
                glossary_items=glossary_filtered,
                tm_items=tm_filtered,
                prev_pages=prev_pages,
                intra_page_done=[],
                batch_items=batch_inputs,
                source_language=project.source_language,
                max_input_tokens=settings.TRANSLATION_MAX_CONTEXT_INPUT_TOKENS,
            )
            est_in_total += in_tok
            est_out_total += sum(max(20, estimate_text_tokens(b.source_text) + 18) for b in chunk)
            batches_out.append(
                {
                    "batch_index": (start // batch_size) + 1,
                    "bubble_count": len(chunk),
                    "short_id_map": {b.short_id: b.bubble_id for b in chunk},
                    "system_instruction": sys_inst,
                    "user_prompt": user_prompt,
                    "meta": meta,
                }
            )
        return TranslationDryRunResponse(
            page_id=page.id,
            provider=prov_name,
            model_name=model_name,
            eligible_bubbles=len(target_bubbles),
            batches=batches_out,
            estimated_input_tokens=est_in_total,
            estimated_output_tokens=est_out_total,
            estimated_cost_usd=_estimate_cost_usd(model_name, est_in_total, est_out_total, settings),
        ).model_dump()

    if not target_bubbles:
        return {"status": "completed", "cached": False, "translated_count": 0, "skipped_manual": len(all_eligible)}

    input_hash = compute_translation_input_hash(
        bubbles=target_bubbles,
        target_language=project.target_language,
        character_notes=project.character_notes,
        chapter_notes=chapter_notes,
        translation_style=project.translation_style,
        glossary_items=glossary_filtered,
        prev_pages=prev_pages,
        provider=prov_name,
        model_name=model_name,
        prompt_version=settings.TRANSLATION_PROMPT_VERSION,
    )

    # Cache check: only if force=False, bubble_ids not narrowed, and all targets have valid non-stale translations
    if not req.force and req.bubble_ids is None:
        latest_run = db.scalar(
            select(ProcessingRun)
            .where(
                ProcessingRun.page_id == page.id,
                ProcessingRun.stage_name == "translation",
                ProcessingRun.status == "completed",
            )
            .order_by(ProcessingRun.completed_at.desc())
        )
        if latest_run and latest_run.input_hash == input_hash:
            all_fresh = all(
                (tr := _current_translation(b, project.target_language)) is not None
                and tr.status != "stale"
                for b in page.bubbles
                if any(t.bubble_id == b.id for t in target_bubbles)
            )
            if all_fresh:
                return {"status": "cached", "cached": True, "input_hash": input_hash, "translated_count": len(target_bubbles)}

    run = ProcessingRun(
        job_id=job_id,
        page_id=page.id,
        stage_name="translation",
        status="running",
        input_hash=input_hash,
        provider=prov_name,
        provider_version=prov.version,
        started_at=_utc_now(),
    )
    db.add(run)
    db.flush()

    intra_page_done: List[Tuple[str, str]] = []
    saved_count = 0
    total_in_tokens = 0
    total_out_tokens = 0
    batch_size = max(1, settings.TRANSLATION_BATCH_SIZE)

    missing_ctx_warning = (
        {
            "code": "missing_prev_context",
            "message": f"Thiếu ngữ cảnh từ trang trước ({', '.join(str(p) for p in missing_prev_pages)}).",
        }
        if missing_prev_pages
        else None
    )

    try:
        for start in range(0, len(target_bubbles), batch_size):
            chunk = target_bubbles[start : start + batch_size]
            batch_inputs = [
                TranslationBubbleInput(
                    short_id=b.short_id,
                    reading_order=b.reading_order,
                    bubble_type=b.bubble_type,
                    source_text=b.source_text,
                    panel_id=b.panel_id,
                    rel_box=b.rel_box,
                )
                for b in chunk
            ]

            accumulated_valid: Dict[str, ValidatedBubbleOutput] = {}
            retry_feedback: Optional[str] = None
            last_report = None

            for attempt in range(settings.TRANSLATION_MAX_RETRIES + 1):
                user_prompt, _est_in, _meta = build_user_prompt_and_trim(
                    system_instruction=sys_inst,
                    character_notes=project.character_notes,
                    chapter_notes=chapter_notes,
                    glossary_items=glossary_filtered,
                    tm_items=tm_filtered,
                    prev_pages=prev_pages,
                    intra_page_done=intra_page_done,
                    batch_items=batch_inputs,
                    source_language=project.source_language,
                    max_input_tokens=settings.TRANSLATION_MAX_CONTEXT_INPUT_TOKENS,
                    retry_feedback=retry_feedback,
                )
                t_req = TranslationRequest(
                    system_instruction=sys_inst,
                    user_prompt=user_prompt,
                    items=batch_inputs,
                    source_language=project.source_language,
                    target_language=project.target_language,
                    model_name=model_name,
                    thinking_level=settings.TRANSLATION_THINKING_LEVEL,
                )
                try:
                    t_resp = prov.translate(t_req)
                except TranslationProviderError as exc:
                    if exc.error_code in ("invalid_json", "invalid_schema", "empty_response") and attempt < settings.TRANSLATION_MAX_RETRIES:
                        retry_feedback = f"Lần trước lỗi định dạng ({exc}); hãy trả đúng JSON schema và đủ các mã bubble_id."
                        continue
                    raise

                if t_resp.input_tokens:
                    total_in_tokens += t_resp.input_tokens
                if t_resp.output_tokens:
                    total_out_tokens += t_resp.output_tokens

                report = validate_translation_batch(
                    expected_bubbles=chunk,
                    returned_items=t_resp.items,
                    glossary_items=glossary_filtered,
                )
                last_report = report

                # Keep valid items from this attempt
                for sid, out_item in report.valid_by_short_id.items():
                    if out_item.valid or sid not in accumulated_valid:
                        accumulated_valid[sid] = out_item

                if not report.has_blocking_errors:
                    break
                if attempt < settings.TRANSLATION_MAX_RETRIES:
                    retry_feedback = " ".join(report.retry_errors)

            # Persist each bubble in chunk (preserve valid ones, flag failed/missing ones)
            per_bubble_in = (total_in_tokens // max(1, len(target_bubbles))) if total_in_tokens else None
            per_bubble_out = (total_out_tokens // max(1, len(target_bubbles))) if total_out_tokens else None

            for b in chunk:
                out_item = accumulated_valid.get(b.short_id)
                warnings_list: List[Dict[str, Any]] = []
                if missing_ctx_warning:
                    warnings_list.append(missing_ctx_warning)

                if out_item is not None:
                    warnings_list.extend(out_item.warnings)
                    tr_text = out_item.translated_text
                    tr_status = "draft"
                    if tr_text:
                        intra_page_done.append((b.source_text, tr_text))
                else:
                    tr_text = ""
                    tr_status = "stale"
                    warnings_list.append(
                        {
                            "code": "translation_missing_after_retry",
                            "message": "Mô hình không trả về bản dịch hợp lệ cho vùng này sau khi thử lại.",
                        }
                    )

                # Mark previous current translations as not current (keep history!)
                prev_currents = list(
                    db.scalars(
                        select(Translation).where(
                            Translation.bubble_id == b.bubble_id,
                            Translation.target_language == project.target_language,
                            Translation.is_current == True,  # noqa: E712
                        )
                    ).all()
                )
                for pc in prev_currents:
                    pc.is_current = False

                db.add(
                    Translation(
                        bubble_id=b.bubble_id,
                        ocr_result_id=b.ocr_result_id,
                        target_language=project.target_language,
                        translated_text=tr_text,
                        provider=prov_name,
                        model_name=model_name,
                        prompt_version=settings.TRANSLATION_PROMPT_VERSION,
                        status=tr_status,
                        is_manual_edit=False,
                        is_current=True,
                        warnings=warnings_list or None,
                        input_tokens=per_bubble_in,
                        output_tokens=per_bubble_out,
                    )
                )
                saved_count += 1

        run.status = "completed"
        run.completed_at = _utc_now()
        run.output_ref = json.dumps(
            {
                "translated_count": saved_count,
                "input_tokens": total_in_tokens,
                "output_tokens": total_out_tokens,
            }
        )
        db.commit()
    except Exception as exc:
        run.status = "failed"
        run.completed_at = _utc_now()
        run.error_message = str(exc)[:500]
        db.commit()
        raise

    return {
        "status": "completed",
        "cached": False,
        "translated_count": saved_count,
        "input_tokens": total_in_tokens,
        "output_tokens": total_out_tokens,
        "missing_context_pages": missing_prev_pages,
    }
