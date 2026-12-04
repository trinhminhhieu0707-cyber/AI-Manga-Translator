"""
Non-destructive suggestion evaluator for text_free / unknown regions (M3b addendum).

Strict design guarantees:
- NEVER modifies bubble_type automatically; only flags suggestions for explicit user review.
- Language-agnostic Unicode & structural heuristics driven purely by Settings (.env).
- Filters out: low OCR confidence, ocr_suspect, invalid/short/noisy length, non-sentence tokens,
  regions near page edges, ignored/dismissed items, and credit/chapter/URL patterns.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple

from app.config import Settings
from app.engines.review_flags import is_ocr_text_suspect

_SENTENCE_PUNCT = set(".?!…,;:。？！、・")


@dataclass(frozen=True)
class BubbleSuggestionResult:
    suggested_type: str
    suggestion_label: str


def _is_near_page_edge(
    bbox: Optional[Sequence[float]],
    page_width: Optional[int],
    page_height: Optional[int],
    settings: Settings,
) -> bool:
    if not bbox or len(bbox) < 4 or not page_width or not page_height or page_width <= 0 or page_height <= 0:
        return False

    x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    margin_x = max(
        float(settings.SUGGESTION_EDGE_MARGIN_MIN_PX),
        min(
            float(settings.SUGGESTION_EDGE_MARGIN_MAX_PX),
            float(page_width) * float(settings.SUGGESTION_EDGE_MARGIN_RATIO),
        ),
    )
    margin_y = max(
        float(settings.SUGGESTION_EDGE_MARGIN_MIN_PX),
        min(
            float(settings.SUGGESTION_EDGE_MARGIN_MAX_PX),
            float(page_height) * float(settings.SUGGESTION_EDGE_MARGIN_RATIO),
        ),
    )
    return (
        x1 < margin_x
        or y1 < margin_y
        or (float(page_width) - x2) < margin_x
        or (float(page_height) - y2) < margin_y
    )


def _matches_excluded_pattern(text: str, patterns: Iterable[str]) -> bool:
    collapsed = re.sub(r"\s+", " ", text).strip()
    if not collapsed:
        return True
    for raw_pattern in patterns:
        if not raw_pattern:
            continue
        try:
            if re.search(raw_pattern, collapsed, flags=re.IGNORECASE | re.UNICODE):
                return True
        except re.error:
            # Skip malformed user pattern rather than crashing bubble listing
            continue
    return False


def _has_plausible_sentence_shape(
    text: str,
    settings: Settings,
) -> bool:
    if "\ufffd" in text:
        return False
    compact = re.sub(r"\s+", "", text)
    tlen = len(compact)
    if tlen < settings.SUGGESTION_MIN_TEXT_LENGTH or tlen > settings.SUGGESTION_MAX_TEXT_LENGTH:
        return False

    letter_count = 0
    digit_count = 0
    for ch in compact:
        cat = unicodedata.category(ch)
        if cat.startswith("L"):
            letter_count += 1
        elif cat.startswith("N"):
            digit_count += 1

    if letter_count < settings.SUGGESTION_MIN_LETTER_COUNT:
        return False
    if (letter_count / tlen) < settings.SUGGESTION_MIN_LETTER_RATIO:
        return False
    if (digit_count / tlen) > settings.SUGGESTION_MAX_DIGIT_RATIO:
        return False

    if settings.SUGGESTION_REJECT_SINGLE_ALLCAPS_TOKEN:
        tokens = [tok for tok in text.strip().split() if tok]
        has_sentence_punct = any(ch in _SENTENCE_PUNCT for ch in compact)
        if (
            len(tokens) == 1
            and compact.isascii()
            and compact.isalpha()
            and compact.isupper()
            and not has_sentence_punct
        ):
            return False

    return True


def evaluate_text_free_suggestion(
    *,
    bubble_type: str,
    source_class: Optional[str],
    is_ignored: bool,
    suggestion_dismissed: bool,
    ocr_text: Optional[str],
    ocr_confidence: Optional[float],
    ocr_status: Optional[str],
    bbox: Optional[Sequence[float]],
    crop_boxes: Optional[Sequence[Sequence[float]]],
    page_width: Optional[int],
    page_height: Optional[int],
    settings: Settings,
) -> Optional[BubbleSuggestionResult]:
    """
    Evaluate whether an unclassified text_free region should be tagged as a candidate
    for narration/speech review. Returns None unless ALL configured checks pass.
    """
    if not settings.SUGGESTION_ENABLED:
        return None
    if is_ignored or suggestion_dismissed:
        return None
    if bubble_type != "unknown" or source_class != "text_free":
        return None
    if ocr_status == "invalidated" or not ocr_text or not ocr_text.strip():
        return None
    if ocr_confidence is None or float(ocr_confidence) < float(settings.SUGGESTION_MIN_OCR_CONFIDENCE):
        return None
    if is_ocr_text_suspect(ocr_text, crop_boxes=crop_boxes):
        return None
    if _is_near_page_edge(bbox, page_width, page_height, settings):
        return None
    if not _has_plausible_sentence_shape(ocr_text, settings):
        return None
    if _matches_excluded_pattern(ocr_text, settings.SUGGESTION_EXCLUDE_PATTERNS):
        return None

    return BubbleSuggestionResult(
        suggested_type=settings.SUGGESTION_DEFAULT_TARGET_TYPE,
        suggestion_label=settings.SUGGESTION_LABEL,
    )

