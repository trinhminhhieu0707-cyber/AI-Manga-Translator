from app.engines.language_detect import infer_page_language_from_ocr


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

