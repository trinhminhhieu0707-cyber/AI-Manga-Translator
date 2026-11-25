from app.engines.bubble_grouping import (
    group_detector_regions,
    sort_text_regions_within_bubble,
)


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

