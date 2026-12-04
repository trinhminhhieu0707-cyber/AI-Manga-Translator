"""
Script-based source language classification for experimental 'auto' mode in M2.

In M2a, Japanese ('ja') is the default and only IMPLEMENTED OCR language.
When source_language='auto' (labeled experimental), OCR output text across the page
is inspected via Unicode script ranges to detect Japanese vs non-Japanese scripts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Optional, Tuple


@dataclass
class AutoDetectLanguageResult:
    detected_language: str  # 'ja' | 'zh' | 'ko' | 'en' | 'unknown'
    is_experimental: bool
    supported_in_m2: bool
    warning: str | None
    script_counts: Dict[str, int]


def classify_unicode_scripts(texts: Iterable[str]) -> Dict[str, int]:
    counts = {
        "kana": 0,      # Hiragana + Katakana (strong Japanese indicator)
        "cjk": 0,       # CJK Unified Ideographs (shared ja/zh)
        "hangul": 0,    # Korean Hangul
        "latin": 0,     # ASCII / Latin letters
    }
    for text in texts:
        for ch in text:
            code = ord(ch)
            if (0x3040 <= code <= 0x309F) or (0x30A0 <= code <= 0x30FF) or (0xFF66 <= code <= 0xFF9F):
                counts["kana"] += 1
            elif (0x4E00 <= code <= 0x9FFF) or (0x3400 <= code <= 0x4DBF):
                counts["cjk"] += 1
            elif (0xAC00 <= code <= 0xD7AF) or (0x1100 <= code <= 0x11FF) or (0x3130 <= code <= 0x318F):
                counts["hangul"] += 1
            elif ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
                counts["latin"] += 1
    return counts


def infer_page_language_from_ocr(
    texts: Iterable[str],
    configured_source_language: str = "ja",
    implemented_languages: Tuple[str, ...] = ("ja",),
) -> AutoDetectLanguageResult:
    """
    Determine page detected_source_language and whether manual review is needed.
    """
    lang = (configured_source_language or "ja").lower()
    if lang != "auto":
        counts = classify_unicode_scripts(texts)
        supported = lang in implemented_languages
        warning = (
            None
            if supported
            else f"OCR provider for language '{lang}' is NOT_IMPLEMENTED in M2."
        )
        return AutoDetectLanguageResult(
            detected_language=lang,
            is_experimental=False,
            supported_in_m2=supported,
            warning=warning,
            script_counts=counts,
        )

    counts = classify_unicode_scripts(texts)
    total_alpha = sum(counts.values())
    if total_alpha == 0:
        return AutoDetectLanguageResult(
            detected_language="unknown",
            is_experimental=True,
            supported_in_m2=False,
            warning="Auto Detect (experimental): no recognizable script characters extracted.",
            script_counts=counts,
        )

    if counts["kana"] >= 1 and (counts["kana"] + counts["cjk"]) >= counts["latin"]:
        return AutoDetectLanguageResult(
            detected_language="ja",
            is_experimental=True,
            supported_in_m2="ja" in implemented_languages,
            warning="Auto Detect (experimental): classified as Japanese ('ja') via Kana script.",
            script_counts=counts,
        )

    if counts["hangul"] > counts["cjk"] and counts["hangul"] >= counts["latin"]:
        return AutoDetectLanguageResult(
            detected_language="ko",
            is_experimental=True,
            supported_in_m2="ko" in implemented_languages,
            warning=(
                "Auto Detect (experimental): Hangul script suspected ('ko'), "
                "but Korean OCR provider is NOT_IMPLEMENTED in M2; please verify."
            ),
            script_counts=counts,
        )

    if counts["latin"] > (counts["kana"] + counts["cjk"] + counts["hangul"]):
        return AutoDetectLanguageResult(
            detected_language="en",
            is_experimental=True,
            supported_in_m2="en" in implemented_languages,
            warning=(
                "Auto Detect (experimental): Latin script suspected ('en'), "
                "but English OCR provider is NOT_IMPLEMENTED in M2; please verify."
            ),
            script_counts=counts,
        )

    if counts["cjk"] > 0 and counts["kana"] == 0:
        return AutoDetectLanguageResult(
            detected_language="unknown",
            is_experimental=True,
            supported_in_m2=False,
            warning=(
                "Auto Detect (experimental): pure Kanji/Hanzi without Kana detected "
                "(could be Chinese or short Japanese Kanji); please verify language."
            ),
            script_counts=counts,
        )

    return AutoDetectLanguageResult(
        detected_language="ja",
        is_experimental=True,
        supported_in_m2="ja" in implemented_languages,
        warning="Auto Detect (experimental): tentative Japanese ('ja') classification.",
        script_counts=counts,
    )


_LANG_VI_LABELS: Dict[str, str] = {
    "ja": "Tiếng Nhật",
    "en": "Tiếng Anh",
    "ko": "Tiếng Hàn",
    "zh": "Tiếng Trung",
}


def check_page_language_mismatch(
    texts: Iterable[str],
    project_source_language: str,
    *,
    page_detected_language: Optional[str] = None,
) -> Optional[str]:
    """
    Return a mild, human-friendly Vietnamese warning when a page's OCR text
    (or previously detected language) appears mismatched with the project's
    configured source_language (e.g. Kana script inside an 'en' project).
    """
    proj_lang = (project_source_language or "").strip().lower()
    if proj_lang in ("", "auto", "unknown"):
        return None

    proj_label = _LANG_VI_LABELS.get(proj_lang, proj_lang)
    counts = classify_unicode_scripts(texts)
    total = sum(counts.values())

    if total > 0:
        if proj_lang == "en":
            if counts["kana"] >= 3 or (
                counts["kana"] >= 1 and (counts["kana"] + counts["cjk"]) > counts["latin"]
            ):
                return (
                    f"Trang này có nhiều ký tự tiếng Nhật (Kana/Kanji) nhưng dự án đang đặt Ngôn ngữ nguồn là {proj_label}. "
                    f"Nếu đây là truyện tiếng Nhật, hãy đổi Ngôn ngữ nguồn của dự án sang Tiếng Nhật."
                )
            if counts["hangul"] >= 3 or counts["hangul"] > counts["latin"]:
                return (
                    f"Trang này có nhiều ký tự tiếng Hàn (Hangul), có thể không khớp Ngôn ngữ nguồn {proj_label} của dự án."
                )
        elif proj_lang == "ja":
            if counts["hangul"] >= 3 and counts["hangul"] > (counts["kana"] + counts["cjk"]):
                return (
                    f"Trang này có nhiều ký tự tiếng Hàn (Hangul), có thể không khớp Ngôn ngữ nguồn {proj_label} của dự án."
                )
            if (
                counts["latin"] >= 12
                and counts["kana"] == 0
                and counts["cjk"] == 0
                and counts["latin"] > 0.8 * total
            ):
                return (
                    f"Trang này chủ yếu gồm chữ Latin/Tiếng Anh, có thể không khớp Ngôn ngữ nguồn {proj_label} của dự án."
                )
        elif proj_lang == "ko":
            if counts["kana"] >= 3 and counts["kana"] > counts["hangul"]:
                return (
                    f"Trang này có nhiều ký tự tiếng Nhật (Kana), có thể không khớp Ngôn ngữ nguồn {proj_label} của dự án."
                )
        elif proj_lang == "zh":
            if counts["kana"] >= 3:
                return (
                    f"Trang này có nhiều ký tự tiếng Nhật (Kana), có thể không khớp Ngôn ngữ nguồn {proj_label} của dự án."
                )
            if counts["hangul"] >= 3:
                return (
                    f"Trang này có nhiều ký tự tiếng Hàn (Hangul), có thể không khớp Ngôn ngữ nguồn {proj_label} của dự án."
                )
        return None

    det_lang = (page_detected_language or "").strip().lower()
    if det_lang and det_lang not in ("auto", "unknown", proj_lang):
        det_label = _LANG_VI_LABELS.get(det_lang, det_lang)
        return (
            f"Trang này trước đó được nhận diện là {det_label}, khác với Ngôn ngữ nguồn hiện tại của dự án ({proj_label})."
        )
    return None

