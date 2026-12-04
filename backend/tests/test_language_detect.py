from app.engines.language_detect import (
    check_page_language_mismatch,
    infer_page_language_from_ocr,
)


def test_explicit_ja_language_not_marked_experimental():
    res = infer_page_language_from_ocr(["こんにちは世界"], configured_source_language="ja")
    assert res.detected_language == "ja"
    assert res.is_experimental is False
    assert res.supported_in_m2 is True
    assert res.warning is None


def test_auto_mode_labeled_experimental_and_detects_japanese():
    res = infer_page_language_from_ocr(["おはようございます", "今日はいい天気"], configured_source_language="auto")
    assert res.detected_language == "ja"
    assert res.is_experimental is True
    assert res.supported_in_m2 is True
    assert res.warning is not None and "experimental" in res.warning.lower()


def test_auto_mode_flags_unsupported_script_as_experimental_warning():
    res_en = infer_page_language_from_ocr(["Hello world comic"], configured_source_language="auto")
    assert res_en.detected_language == "en"
    assert res_en.is_experimental is True
    assert res_en.supported_in_m2 is False
    assert "NOT_IMPLEMENTED" in (res_en.warning or "")

    res_ko = infer_page_language_from_ocr(["안녕하세요"], configured_source_language="auto")
    assert res_ko.detected_language == "ko"
    assert res_ko.is_experimental is True
    assert res_ko.supported_in_m2 is False
    assert "NOT_IMPLEMENTED" in (res_ko.warning or "")


def test_check_page_language_mismatch_detects_kana_in_en_project():
    warn = check_page_language_mismatch(["ねえねえ、大丈夫！？"], "en")
    assert warn is not None
    assert "Tiếng Nhật" in warn and "Tiếng Anh" in warn

    # Matching language or 'auto' produces no warning
    assert check_page_language_mismatch(["ねえねえ、大丈夫！？"], "ja") is None
    assert check_page_language_mismatch(["ねえねえ、大丈夫！？"], "auto") is None
    assert check_page_language_mismatch(["Hello world!"], "en") is None
    assert (
        check_page_language_mismatch([], "en", page_detected_language="ja")
        is not None
    )

