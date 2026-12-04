from app.engines.bubble_grouping import (
    group_detector_regions,
    sort_text_regions_within_bubble,
)
from app.engines.review_flags import compute_review_reasons


def test_multi_column_vertical_text_regions_inside_one_bubble_rtl():
    """
    A single vertical Japanese speech bubble containing 3 columns:
    Rightmost column (x=250..290) MUST come first, middle second, leftmost last;
    two chunks in the same column go top-to-bottom.
    """
    regions = [
        (100, 50, 140, 260),   # Left column
        (175, 160, 215, 270),  # Middle column lower half
        (250, 50, 290, 260),   # Rightmost column
        (175, 50, 215, 150),   # Middle column upper half
    ]
    ordered = sort_text_regions_within_bubble(regions, orientation="vertical", reading_direction="rtl")
    assert ordered == [
        (250, 50, 290, 260),
        (175, 50, 215, 150),
        (175, 160, 215, 270),
        (100, 50, 140, 260),
    ]


def test_text_free_does_not_default_to_speech():
    """text_free detections MUST map to 'unknown' + status='needs_review', NEVER 'speech'."""
    detections = [
        {"bbox": [100, 100, 350, 400], "region_type": "bubble", "score": 0.92},
        {"bbox": [130, 130, 320, 370], "region_type": "text_bubble", "score": 0.88},
        {"bbox": [500, 500, 720, 620], "region_type": "text_free", "score": 0.79},
    ]
    grouped = group_detector_regions(detections, reading_direction="rtl", default_lang="ja")
    assert len(grouped) == 2

    speech_item = next(g for g in grouped if g.source_class == "bubble+text_bubble")
    assert speech_item.bubble_type == "speech"
    assert speech_item.status == "detected"

    free_item = next(g for g in grouped if g.source_class == "text_free")
    assert free_item.bubble_type == "unknown"
    assert free_item.status == "needs_review"


def test_review_reasons_split_thresholds():
    # Clean speech bubble: det=0.85 (>=0.50), ocr=0.95 (>=0.88) -> NO review needed
    assert (
        compute_review_reasons(
            bubble_type="speech",
            source_class="bubble+text_bubble",
            det_confidence=0.85,
            is_manual_bubble=False,
            ocr_text="こんにちは",
            ocr_confidence=0.95,
            ocr_is_manual_edit=False,
            ocr_status="valid",
            low_det_threshold=0.50,
            low_ocr_threshold=0.88,
        )
        == []
    )

    # Only detection score is low
    assert compute_review_reasons(
        bubble_type="speech",
        source_class="bubble+text_bubble",
        det_confidence=0.42,
        is_manual_bubble=False,
        ocr_text="こんにちは",
        ocr_confidence=0.95,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
    ) == ["detection_low"]

    # Only OCR confidence is low
    assert compute_review_reasons(
        bubble_type="speech",
        source_class="bubble+text_bubble",
        det_confidence=0.85,
        is_manual_bubble=False,
        ocr_text="こんにちは",
        ocr_confidence=0.72,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
    ) == ["ocr_low"]

    # Empty OCR + text_free reports both explicit reasons
    assert compute_review_reasons(
        bubble_type="unknown",
        source_class="text_free",
        det_confidence=0.70,
        is_manual_bubble=False,
        ocr_text="   ",
        ocr_confidence=0.0,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
    ) == ["text_free", "ocr_empty", "ocr_low"]


def test_cross_class_dedup_prefers_higher_reliability_class_then_score():
    """
    Coordinate-based cross-class deduplication:
    1) Exact identical bbox between text_bubble (orphan) and text_free (Rin #12/#13 pattern):
       keeps text_bubble_orphan (speech) even when text_free has a higher raw confidence.
    2) Strong overlap between bubble_only and text_free: keeps bubble_only.
    3) Weakly overlapping or disjoint text_free beside text_bubble_orphan: both preserved.
    """
    detections = [
        # Pair 1: exact same bbox (orphan speech 0.5153 vs text_free 0.8469)
        {"bbox": [313.8, 527.3, 349.6, 664.3], "region_type": "text_bubble", "score": 0.5153},
        {"bbox": [313.8, 527.3, 349.6, 664.3], "region_type": "text_free", "score": 0.8469},
        # Pair 2: outer bubble_only enclosing an overlapping text_free with IoU >= 0.50
        {"bbox": [100.0, 80.0, 220.0, 240.0], "region_type": "bubble", "score": 0.78},
        {"bbox": [105.0, 90.0, 210.0, 230.0], "region_type": "text_free", "score": 0.91},
        # Pair 3: bubble_only overlapped by larger text_bubble_orphan (low tb cont <0.45, high min-area cont >=0.75)
        {"bbox": [480.0, 80.0, 560.0, 160.0], "region_type": "bubble", "score": 0.70},
        {"bbox": [450.0, 60.0, 620.0, 230.0], "region_type": "text_bubble", "score": 0.85},
        # Separate disjoint text_free
        {"bbox": [40.0, 500.0, 180.0, 560.0], "region_type": "text_free", "score": 0.80},
    ]
    grouped = group_detector_regions(detections, reading_direction="rtl", default_lang="ja")
    assert len(grouped) == 4

    by_x = sorted(grouped, key=lambda g: round(g.bbox[0], 1))
    assert [round(g.bbox[0], 1) for g in by_x] == [40.0, 100.0, 313.8, 480.0]
    assert [g.source_class for g in by_x] == [
        "text_free",
        "bubble_only",
        "text_bubble_orphan",
        "bubble_only",
    ]
    assert by_x[2].bubble_type == "speech"


def test_cross_class_dedup_suppresses_text_free_matching_inner_text_region():
    """
    Coordinate-based cross-class deduplication (tora #11/#14 pattern):
    1) text_free bbox identical to text_region inside bubble+text_bubble -> suppress text_free
       even if text_free score is higher than bubble+text_bubble average score.
    2) Two overlapping text_free boxes -> keep the higher-confidence one.
    3) Adjacent/partially overlapping distinct boxes (cmin=0.66 < 0.75, IoU=0.12 < 0.50,
       like tora #17/#18) -> both preserved.
    """
    detections = [
        # Tora #11 outer bubble + inner text_bubble + #14 duplicate text_free
        {"bbox": [459.91, 1144.74, 589.14, 1382.08], "region_type": "bubble", "score": 0.6359},
        {"bbox": [503.78, 1211.98, 558.25, 1314.30], "region_type": "text_bubble", "score": 0.6359},
        {"bbox": [503.78, 1211.98, 558.25, 1314.30], "region_type": "text_free", "score": 0.9500},
        # Overlapping same-class text_free -> keep 0.89 over 0.42
        {"bbox": [50.0, 50.0, 150.0, 100.0], "region_type": "text_free", "score": 0.42},
        {"bbox": [52.0, 52.0, 148.0, 98.0], "region_type": "text_free", "score": 0.89},
        # Adjacent distinct text_free boxes (cmin ~ 0.66 < 0.75) -> both preserved
        {"bbox": [114.60, 1800.63, 656.08, 1854.77], "region_type": "text_free", "score": 0.6040},
        {"bbox": [588.03, 1800.69, 690.00, 1855.31], "region_type": "text_free", "score": 0.4880},
    ]
    grouped = group_detector_regions(detections, reading_direction="rtl", default_lang="ja")
    assert len(grouped) == 4, (
        f"Expected 4 logical bubbles, got {len(grouped)}: {[(g.source_class, g.bbox) for g in grouped]}"
    )

    by_x = sorted(grouped, key=lambda g: round(g.bbox[0], 1))
    assert [round(g.bbox[0], 1) for g in by_x] == [52.0, 114.6, 459.9, 588.0]
    assert [g.source_class for g in by_x] == [
        "text_free",
        "text_free",
        "bubble+text_bubble",
        "text_free",
    ]
    assert round(by_x[0].confidence, 2) == 0.89
    assert by_x[2].bubble_type == "speech"


def test_ocr_suspect_review_reason_patterns_and_crop_density():
    # 1. Multi-run repeated character hallucination (even with high confidence)
    assert "ocr_suspect" in compute_review_reasons(
        bubble_type="unknown",
        source_class="text_free",
        det_confidence=0.80,
        is_manual_bubble=False,
        ocr_text="あああぁぁぁぅぅぅっっっ、ああっああんっあっ",
        ocr_confidence=0.92,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
        crop_boxes=[[440.0, 320.0, 470.0, 620.0]],
    )

    # 2. Repeated short substring loop
    assert "ocr_suspect" in compute_review_reasons(
        bubble_type="speech",
        source_class="bubble+text_bubble",
        det_confidence=0.92,
        is_manual_bubble=False,
        ocr_text="またまたまたまた",
        ocr_confidence=0.95,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
        crop_boxes=[[100.0, 100.0, 220.0, 260.0]],
    )

    # 3. Absurd character count crammed into tiny crop box (41 chars in 65x60px)
    assert "ocr_suspect" in compute_review_reasons(
        bubble_type="unknown",
        source_class="text_free",
        det_confidence=0.90,
        is_manual_bubble=False,
        ocr_text="日本人は1000年以上の日本では、2017年12月17日から10月19日に開催されています。",
        ocr_confidence=0.91,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
        crop_boxes=[[288.0, 134.0, 353.0, 194.0]],
    )

    # 4. Normal low-res 2-column bubble (22 chars in 52.7x92.8px) stays clean
    assert compute_review_reasons(
        bubble_type="speech",
        source_class="bubble+text_bubble",
        det_confidence=0.91,
        is_manual_bubble=False,
        ocr_text="日本刀でダチ斬りつけたとかマジ頭イッてるし",
        ocr_confidence=0.99,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
        crop_boxes=[[324.3, 501.5, 377.0, 594.3]],
    ) == []

    # 5. Manual edit never triggers ocr_suspect
    assert compute_review_reasons(
        bubble_type="speech",
        source_class="bubble+text_bubble",
        det_confidence=0.90,
        is_manual_bubble=False,
        ocr_text="ああああああ",
        ocr_confidence=1.0,
        ocr_is_manual_edit=True,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
        crop_boxes=[[10.0, 10.0, 30.0, 30.0]],
    ) == []


def test_punctuation_only_suppresses_ocr_low_and_respects_custom_chars():
    from app.engines.review_flags import is_punctuation_only_text, resolve_bubble_review_state

    # Common punctuation-only strings across scripts/symbols must NOT trigger ocr_low
    for text in ["...", "…", "!!", "?", "・・", ". . ! ?"]:
        assert is_punctuation_only_text(text) is True
        reasons = compute_review_reasons(
            bubble_type="speech",
            source_class="bubble+text_bubble",
            det_confidence=0.92,
            is_manual_bubble=False,
            ocr_text=text,
            ocr_confidence=0.45,
            ocr_is_manual_edit=False,
            ocr_status="valid",
            low_det_threshold=0.50,
            low_ocr_threshold=0.88,
        )
        assert reasons == []
        needs_rev, r_list, is_punct = resolve_bubble_review_state(
            bubble_type="speech",
            bubble_status="needs_review",  # stale status from prior run clears for pure punctuation
            source_class="bubble+text_bubble",
            det_confidence=0.92,
            is_manual_bubble=False,
            ocr_text=text,
            ocr_confidence=0.45,
            ocr_is_manual_edit=False,
            ocr_status="valid",
            low_det_threshold=0.50,
            low_ocr_threshold=0.88,
        )
        assert is_punct is True
        assert needs_rev is False
        assert r_list == []

    # Mixed text or empty text does NOT qualify as punctuation_only
    assert is_punctuation_only_text("あ...") is False
    assert is_punctuation_only_text("Hello!") is False
    assert is_punctuation_only_text("   ") is False

    # Configurable character list overrides default behavior (not hardcoded to Japanese)
    assert is_punctuation_only_text("§", punctuation_chars=".!?") is False
    assert is_punctuation_only_text("§", punctuation_chars=".!?§") is True
    assert compute_review_reasons(
        bubble_type="speech",
        source_class="bubble+text_bubble",
        det_confidence=0.92,
        is_manual_bubble=False,
        ocr_text="!!",
        ocr_confidence=0.45,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
        punctuation_chars=".",
    ) == ["ocr_low"]


def test_punct_only_group_priority_single_group():
    """
    Each bubble belongs to exactly ONE primary group.
    Priority: Cần xem lại > Chỉ có dấu câu > Ổn.
    - punct-only neutralizes: ocr_low, ocr_suspect, ocr_empty, bubble_only
    - punct-only does NOT neutralize: detection_low, text_free, text_bubble_orphan
    """
    from app.engines.review_flags import resolve_bubble_review_state

    base = dict(
        bubble_type="speech",
        bubble_status="detected",
        is_manual_bubble=False,
        ocr_text="...",
        ocr_confidence=0.45,
        ocr_is_manual_edit=False,
        ocr_status="valid",
        low_det_threshold=0.50,
        low_ocr_threshold=0.88,
    )

    # Case A: punct-only + good det + bubble_only -> "Chỉ có dấu câu" (robin #6)
    nr, reasons, ip = resolve_bubble_review_state(
        **base, source_class="bubble_only", det_confidence=0.881
    )
    assert ip is True
    assert nr is False
    assert "bubble_only" in reasons

    # Case B: punct-only + LOW det -> "Cần xem lại" (robin #11)
    nr, reasons, ip = resolve_bubble_review_state(
        **base, source_class="bubble_only", det_confidence=0.403
    )
    assert ip is True
    assert nr is True
    assert "detection_low" in reasons
    assert "bubble_only" in reasons

    # Case C: punct-only + text_free -> "Cần xem lại"
    nr, reasons, ip = resolve_bubble_review_state(
        **base, source_class="text_free", det_confidence=0.70
    )
    assert ip is True
    assert nr is True
    assert "text_free" in reasons

    # Mutual exclusion across all variants
    for src, det, expected_nr in [
        ("bubble+text_bubble", 0.90, False),
        ("bubble_only", 0.881, False),
        ("bubble_only", 0.403, True),
        ("text_free", 0.70, True),
    ]:
        nr2, _, ip2 = resolve_bubble_review_state(
            **base, source_class=src, det_confidence=det
        )
        assert nr2 == expected_nr
        assert not (nr2 and not expected_nr)
        if nr2:
            assert expected_nr is True
        elif ip2:
            assert expected_nr is False

