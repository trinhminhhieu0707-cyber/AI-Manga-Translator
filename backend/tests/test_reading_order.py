from app.engines.reading_order import ReadingOrderNode, compute_reading_order


def test_manga_rtl_reading_order_across_rows():
    """Manga RTL: top row right-to-left, then bottom row right-to-left."""
    nodes = [
        ReadingOrderNode(item_id="top_left", bbox=(80, 80, 300, 350)),
        ReadingOrderNode(item_id="top_right", bbox=(850, 70, 1100, 340)),
        ReadingOrderNode(item_id="bot_left", bbox=(90, 620, 310, 900)),
        ReadingOrderNode(item_id="bot_right", bbox=(840, 610, 1080, 910)),
    ]
    order = compute_reading_order(nodes, reading_direction="rtl", page_width=1200, page_height=1700)
    assert order == {
        "top_right": 1,
        "top_left": 2,
        "bot_right": 3,
        "bot_left": 4,
    }


def test_comic_ltr_reading_order_with_vertical_stack():
    """Comic LTR: top row left-to-right, stacked bubbles on same X column go top-to-bottom."""
    nodes = [
        ReadingOrderNode(item_id="row1_right_top", bbox=(650, 50, 900, 200)),
        ReadingOrderNode(item_id="row1_right_bot", bbox=(660, 220, 910, 380)),
        ReadingOrderNode(item_id="row1_left", bbox=(80, 70, 320, 350)),
        ReadingOrderNode(item_id="row2_left", bbox=(100, 600, 350, 850)),
    ]
    order = compute_reading_order(nodes, reading_direction="ltr", page_width=1000, page_height=1400)
    assert order == {
        "row1_left": 1,
        "row1_right_top": 2,
        "row1_right_bot": 3,
        "row2_left": 4,
    }


def test_webtoon_single_column_vertical_order():
    """Webtoon tall vertical scroll: strictly top-to-bottom down the strip."""
    nodes = [
        ReadingOrderNode(item_id="b3", bbox=(120, 4200, 420, 4550)),
        ReadingOrderNode(item_id="b1", bbox=(400, 180, 700, 520)),
        ReadingOrderNode(item_id="b2", bbox=(100, 1200, 390, 1540)),
    ]
    order = compute_reading_order(nodes, reading_direction="rtl", page_width=800, page_height=10500)
    assert order == {"b1": 1, "b2": 2, "b3": 3}


def test_manual_order_locked_is_preserved_on_recompute():
    """Locked manual reading orders must not be overwritten when recomputing."""
    nodes = [
        ReadingOrderNode(item_id="a", bbox=(850, 70, 1100, 340), existing_order=3, order_locked=True),
        ReadingOrderNode(item_id="b", bbox=(80, 80, 300, 350)),
        ReadingOrderNode(item_id="c", bbox=(840, 610, 1080, 910)),
    ]
    order = compute_reading_order(
        nodes, reading_direction="rtl", page_width=1200, page_height=1700, preserve_locked=True
    )
    assert order["a"] == 3
    assert set(order.values()) == {1, 2, 3}


def test_panel_id_hook_orders_within_panels_first():
    """When panel_id is supplied (future Panel Detection), bubbles stay grouped inside panels."""
    nodes = [
        # Right panel (panel_r) has two vertically stacked bubbles
        ReadingOrderNode(item_id="r_top", bbox=(700, 60, 1050, 250), panel_id="panel_r"),
        ReadingOrderNode(item_id="r_bot", bbox=(700, 320, 1050, 520), panel_id="panel_r"),
        # Left panel (panel_l) has a bubble at y=150 (higher than r_bot)
        ReadingOrderNode(item_id="l_mid", bbox=(100, 150, 450, 400), panel_id="panel_l"),
    ]
    order = compute_reading_order(nodes, reading_direction="rtl", page_width=1200, page_height=1700)
    # In RTL, panel_r is read completely (r_top -> r_bot) before panel_l (l_mid)
    assert order == {"r_top": 1, "r_bot": 2, "l_mid": 3}

