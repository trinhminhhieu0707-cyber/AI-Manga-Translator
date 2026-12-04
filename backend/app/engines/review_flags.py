"""
Shared review-flag and reason calculation for M2a detection + OCR results.

Keeps detection score and OCR confidence thresholds strictly separate and
produces explicit human/UI-readable reason codes.
"""

from __future__ import annotations

import re
from typing import List, Optional, Sequence


_MULTI_SINGLE_RUN_RE = re.compile(r"([^\W_])\1{2,}", re.UNICODE)
_LONG_CHAR_RUN_RE = re.compile(r"([^\W_])\1{4,}", re.UNICODE)
_SUBSTR_REPEAT_RE = re.compile(r"(.{2,8})\1{2,}")

# Language-agnostic default punctuation/symbol characters (overridable via OCR_PUNCTUATION_ONLY_CHARS in .env)
DEFAULT_OCR_PUNCTUATION_ONLY_CHARS: str = (
    ".,!?;:'\"`~〜～-_=+*#@$%^&()[]{}<>/\\|"
    "…‥・･·•—–―！？．，、。：；「」『』（）［］｛｝【】〈〉《》‘’“”♪♫☆★♡♥"
)


def is_punctuation_only_text(
    ocr_text: Optional[str],
    punctuation_chars: Optional[str] = None,
) -> bool:
    """
    Return True when non-whitespace OCR text consists solely of configured
    punctuation/symbol characters (language-agnostic).
    """
    if not ocr_text:
        return False
    compact = re.sub(r"\s+", "", ocr_text)
    if not compact:
        return False
    allowed_raw = DEFAULT_OCR_PUNCTUATION_ONLY_CHARS if punctuation_chars is None else punctuation_chars
    allowed = set(allowed_raw)
    if not allowed:
        return False
    return all(ch in allowed for ch in compact)


_LONG_ASCII_SPACELESS_RE = re.compile(r"[A-Za-z]{22,}")


def _is_latin_ocr_provider(ocr_provider: Optional[str]) -> bool:
    prov = (ocr_provider or "").strip().lower()
    return prov == "rapidocr_en" or prov.startswith("rapidocr_")


def is_ocr_text_suspect(
    ocr_text: Optional[str],
    crop_boxes: Optional[Sequence[Sequence[float]]] = None,
    *,
    ocr_provider: Optional[str] = None,
) -> bool:
    """
    Detect likely OCR hallucinations even when confidence appears high:
    1) Abnormal repeated characters or short substring loops.
    2) Absurdly dense/long text relative to crop pixel area or minimum dimension.
    3) For Latin/English providers (e.g. rapidocr_en), long spaceless ASCII runs
       (>= 22 letters) that indicate missing word spaces.
    Note for M4: translation prompts should warn the LLM that English OCR source
    text may occasionally lack spaces between words.
    """
    if not ocr_text:
        return False
    compact = re.sub(r"\s+", "", ocr_text)
    if not compact:
        return False

    if _LONG_CHAR_RUN_RE.search(compact):
        return True
    if _SUBSTR_REPEAT_RE.search(compact):
        return True
    if len(_MULTI_SINGLE_RUN_RE.findall(compact)) >= 3:
        return True
    if len(compact) >= 12 and (len(set(compact)) / len(compact)) <= 0.25:
        return True

    is_latin = _is_latin_ocr_provider(ocr_provider)
    if is_latin and _LONG_ASCII_SPACELESS_RE.search(ocr_text):
        return True

    if crop_boxes:
        valid_dims = []
        for box in crop_boxes:
            if len(box) >= 4:
                bw = max(1.0, float(box[2]) - float(box[0]))
                bh = max(1.0, float(box[3]) - float(box[1]))
                valid_dims.append((bw, bh))
        if valid_dims:
            total_area = sum(bw * bh for bw, bh in valid_dims)
            min_side = min(min(bw, bh) for bw, bh in valid_dims)
            tlen = len(compact)
            if is_latin:
                if min_side < 6.0 and tlen >= 10:
                    return True
                if min_side < 10.0 and tlen >= 18:
                    return True
                if tlen >= 16 and (total_area / tlen) < 55.0:
                    return True
            else:
                if min_side < 8.0 and tlen >= 6:
                    return True
                if min_side < 12.0 and tlen >= 12:
                    return True
                if tlen >= 12 and (total_area / tlen) < 145.0:
                    return True

    return False


def compute_review_reasons(
    *,
    bubble_type: str,
    source_class: Optional[str],
    det_confidence: float,
    is_manual_bubble: bool,
    ocr_text: Optional[str],
    ocr_confidence: Optional[float],
    ocr_is_manual_edit: bool,
    ocr_status: Optional[str],
    low_det_threshold: float,
    low_ocr_threshold: float,
    crop_boxes: Optional[Sequence[Sequence[float]]] = None,
    punctuation_chars: Optional[str] = None,
    ocr_provider: Optional[str] = None,
) -> List[str]:
    reasons: List[str] = []

    if not is_manual_bubble and det_confidence < low_det_threshold:
        reasons.append("detection_low")

    if source_class == "text_free" or (bubble_type == "unknown" and not is_manual_bubble):
        reasons.append("text_free")
    elif source_class == "bubble_only":
        reasons.append("bubble_only")
    elif source_class == "text_bubble_orphan":
        reasons.append("text_bubble_orphan")

    punct_only = (
        ocr_status != "invalidated"
        and is_punctuation_only_text(ocr_text, punctuation_chars=punctuation_chars)
    )

    if ocr_status == "invalidated":
        reasons.append("ocr_invalidated")
    elif ocr_text is not None:
        if not ocr_text.strip():
            reasons.append("ocr_empty")
        elif (
            not ocr_is_manual_edit
            and not punct_only
            and is_ocr_text_suspect(ocr_text, crop_boxes=crop_boxes, ocr_provider=ocr_provider)
        ):
            reasons.append("ocr_suspect")
        if (
            ocr_confidence is not None
            and not ocr_is_manual_edit
            and not punct_only
            and ocr_confidence < low_ocr_threshold
        ):
            reasons.append("ocr_low")

    return reasons


# Reasons that punctuation-only text neutralizes (ocr quality + bubble_only structural).
# detection_low and text_free are NOT neutralized: a low-confidence or text-free frame
# still needs human review even when the detected text is punctuation-only.
_PUNCT_NEUTRALIZED_REASONS: frozenset[str] = frozenset(
    {"ocr_low", "ocr_suspect", "ocr_empty", "bubble_only"}
)


def resolve_bubble_review_state(
    *,
    bubble_type: str,
    bubble_status: str,
    source_class: Optional[str],
    det_confidence: float,
    is_manual_bubble: bool,
    ocr_text: Optional[str],
    ocr_confidence: Optional[float],
    ocr_is_manual_edit: bool,
    ocr_status: Optional[str],
    low_det_threshold: float,
    low_ocr_threshold: float,
    crop_boxes: Optional[Sequence[Sequence[float]]] = None,
    punctuation_chars: Optional[str] = None,
    ocr_provider: Optional[str] = None,
) -> tuple[bool, List[str], bool]:
    """
    Compute (needs_review, review_reasons, is_punctuation_only) consistently across
    page summaries, bubble listings, and pipeline stages.

    Group priority (single group per bubble):
      1. Chưa xóa xong   – inpaint_dirty (tracked at call site, not here)
      2. Cần xem lại chữ – needs_review=True
      3. Chỉ có dấu câu  – is_punctuation_only=True (needs_review=False)
      4. Ổn              – everything else

    Punct-only neutralization:
      When is_punctuation_only=True, reasons in _PUNCT_NEUTRALIZED_REASONS
      (ocr_low, ocr_suspect, ocr_empty, bubble_only) are removed from the
      active set when deciding needs_review.  They are KEPT in the returned
      reasons list so the UI can still show them as informational chips.
      detection_low and text_free are NOT neutralized: low-confidence or
      text-free frames still need review regardless of punctuation content.

    Status sync:
      The returned needs_review is the single source of truth.  Callers that
      persist Bubble.status should use this value; never read Bubble.status
      alone to decide display group.
    """
    ocr_invalidated = ocr_status == "invalidated"
    is_punct_only = bool(
        not ocr_invalidated
        and is_punctuation_only_text(ocr_text, punctuation_chars=punctuation_chars)
    )
    reasons = compute_review_reasons(
        bubble_type=bubble_type,
        source_class=source_class,
        det_confidence=det_confidence,
        is_manual_bubble=is_manual_bubble,
        ocr_text=ocr_text,
        ocr_confidence=ocr_confidence,
        ocr_is_manual_edit=ocr_is_manual_edit,
        ocr_status=ocr_status,
        low_det_threshold=low_det_threshold,
        low_ocr_threshold=low_ocr_threshold,
        crop_boxes=crop_boxes,
        punctuation_chars=punctuation_chars,
        ocr_provider=ocr_provider,
    )
    is_reviewed = bubble_status == "reviewed" and not ocr_invalidated
    if is_reviewed:
        reasons = []

    # Active reasons: when punct-only, remove neutralizable reasons before
    # deciding needs_review.  Full reasons list is still returned for chip display.
    if is_punct_only and not is_reviewed:
        active_reasons = [r for r in reasons if r not in _PUNCT_NEUTRALIZED_REASONS]
    else:
        active_reasons = reasons

    # needs_review = True  →  "Cần xem lại chữ"
    # needs_review = False + is_punct_only = True  →  "Chỉ có dấu câu"
    # needs_review = False + is_punct_only = False  →  "Ổn"
    needs_review = bool(active_reasons)
    return needs_review, reasons, is_punct_only


def check_low_resolution_warning(
    width: int,
    height: int,
    long_edge_threshold: int = 800,
) -> Optional[str]:
    """Return a clear warning message if the page's long edge is below the configured threshold."""
    long_edge = max(width, height)
    if long_edge < long_edge_threshold:
        return (
            f"Low resolution image ({width}x{height}px, long edge {long_edge}px < {long_edge_threshold}px): "
            "detection and OCR accuracy may be degraded."
        )
    return None

