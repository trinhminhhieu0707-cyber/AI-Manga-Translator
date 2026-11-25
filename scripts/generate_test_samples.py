"""
Generate synthetic Japanese manga & webtoon sample images using Pillow + Noto Sans JP (SIL OFL 1.1).

Produces clean, copyright-free sample pages and >= 30 individual Japanese crops
with exact ground-truth bounding boxes, reading orders, and source texts for:
- Automated integration tests (slow tests)
- ONNX vs PyTorch OCR comparison (>= 30 crops)
- CPU detection + OCR speed, peak RAM, and recall benchmarking
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple
from PIL import Image, ImageDraw, ImageFont


REPO_ROOT = Path(__file__).resolve().parent.parent
FONT_PATH = REPO_ROOT / "assets" / "fonts" / "NotoSansJP.ttf"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_manga"


# Ground-truth Japanese lines (single & multi-column, standard speech + narration)
CROP_TEXTS_32: List[Dict[str, Any]] = [
    {"id": "c01", "lines": ["こんにちは", "元気ですか"], "orientation": "vertical"},
    {"id": "c02", "lines": ["待て！", "逃がさないぞ"], "orientation": "vertical"},
    {"id": "c03", "lines": ["本当に", "大丈夫なのか？"], "orientation": "vertical"},
    {"id": "c04", "lines": ["約束した", "はずだろう"], "orientation": "vertical"},
    {"id": "c05", "lines": ["まさか", "そんなことが"], "orientation": "vertical"},
    {"id": "c06", "lines": ["ありがとう", "助かったよ"], "orientation": "vertical"},
    {"id": "c07", "lines": ["気をつけろ", "奴が来る！"], "orientation": "vertical"},
    {"id": "c08", "lines": ["どうして", "ここにいるの？"], "orientation": "vertical"},
    {"id": "c09", "lines": ["時間がない", "急ごう！"], "orientation": "vertical"},
    {"id": "c10", "lines": ["信じられない", "すごい力だ"], "orientation": "vertical"},
    {"id": "c11", "lines": ["お前の勝ちだ"], "orientation": "vertical"},
    {"id": "c12", "lines": ["まだ終わって", "いないぞ！"], "orientation": "vertical"},
    {"id": "c13", "lines": ["秘密の場所は", "山の向こうだ"], "orientation": "vertical"},
    {"id": "c14", "lines": ["おはようございます", "先輩"], "orientation": "vertical"},
    {"id": "c15", "lines": ["すみません", "遅れました"], "orientation": "vertical"},
    {"id": "c16", "lines": ["絶対に", "諦めない！"], "orientation": "vertical"},
    {"id": "c17", "lines": ["次の駅で", "降りましょう"], "orientation": "vertical"},
    {"id": "c18", "lines": ["静かにしろ", "聞こえるぞ"], "orientation": "vertical"},
    {"id": "c19", "lines": ["これは夢か", "現実なのか"], "orientation": "vertical"},
    {"id": "c20", "lines": ["準備はいいか", "行くぞ！"], "orientation": "vertical"},
    {"id": "c21", "lines": ["今日はとても", "寒いですね"], "orientation": "vertical"},
    {"id": "c22", "lines": ["なぜ笑うんだ"], "orientation": "vertical"},
    {"id": "c23", "lines": ["必ず戻って", "来るから"], "orientation": "vertical"},
    {"id": "c24", "lines": ["名前を教えて", "くれませんか"], "orientation": "vertical"},
    {"id": "c25", "lines": ["もう少しだけ", "待ってくれ"], "orientation": "vertical"},
    {"id": "c26", "lines": ["力を合わせて", "戦おう！"], "orientation": "vertical"},
    {"id": "c27", "lines": ["それは違う", "と思うよ"], "orientation": "vertical"},
    {"id": "c28", "lines": ["ついに見つけた", "伝説の剣だ"], "orientation": "vertical"},
    {"id": "c29", "lines": ["明日の朝", "出発します"], "orientation": "vertical"},
    {"id": "c30", "lines": ["お任せください"], "orientation": "vertical"},
    {"id": "c31", "lines": ["ここから先へは行かせない"], "orientation": "horizontal"},
    {"id": "c32", "lines": ["第１話　始まりの朝"], "orientation": "horizontal"},
]


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    if not FONT_PATH.exists():
        raise FileNotFoundError(
            f"Missing SIL OFL font at {FONT_PATH}. Ensure assets/fonts/NotoSansJP.ttf exists."
        )
    font = ImageFont.truetype(str(FONT_PATH), size=size)
    # Use Medium/SemiBold axis if variable font supports it for crisp comic readability
    try:
        axes = font.get_variation_axes()
        if axes:
            font.set_variation_by_axes([600])
    except Exception:
        pass
    return font


def _draw_vertical_column(
    draw: ImageDraw.ImageDraw,
    text: str,
    cx: float,
    top_y: float,
    font: ImageFont.FreeTypeFont,
    line_step: int,
    fill: Tuple[int, int, int] = (15, 15, 15),
) -> Tuple[float, float, float, float]:
    """Draw a vertical Japanese character column and return its tight bbox."""
    min_x, min_y = float("inf"), float("inf")
    max_x, max_y = float("-inf"), float("-inf")
    y = top_y
    for ch in text:
        # Rotate prolonged sound mark or punctuation slightly when vertical if needed
        draw_ch = "｜" if ch == "ー" else ch
        bbox = draw.textbbox((cx, y), draw_ch, font=font, anchor="mt")
        draw.text((cx, y), draw_ch, font=font, fill=fill, anchor="mt")
        min_x = min(min_x, bbox[0])
        min_y = min(min_y, bbox[1])
        max_x = max(max_x, bbox[2])
        max_y = max(max_y, bbox[3])
        y += line_step
    return (min_x, min_y, max_x, max_y)


def _draw_speech_bubble(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    lines: List[str],
    orientation: str,
    font: ImageFont.FreeTypeFont,
    font_size: int,
) -> Tuple[List[int], List[List[int]]]:
    """Draw a white manga speech balloon with thick ink border and Japanese text."""
    x1, y1, x2, y2 = box
    draw.ellipse([x1, y1, x2, y2], fill=(255, 255, 255), outline=(20, 20, 20), width=4)

    text_boxes: List[List[int]] = []
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0

    if orientation == "vertical":
        col_step = int(font_size * 1.35)
        char_step = int(font_size * 1.18)
        n_cols = len(lines)
        # First line in RTL manga goes on the RIGHTMOST column
        start_x = cx + (n_cols - 1) * col_step / 2.0
        for idx, line in enumerate(lines):
            col_cx = start_x - idx * col_step
            total_h = len(line) * char_step
            top_y = cy - total_h / 2.0
            tb = _draw_vertical_column(draw, line, col_cx, top_y, font, char_step)
            text_boxes.append([int(tb[0] - 4), int(tb[1] - 4), int(tb[2] + 4), int(tb[3] + 4)])
    else:
        line_step = int(font_size * 1.35)
        total_h = len(lines) * line_step
        y = cy - total_h / 2.0
        for line in lines:
            tb = draw.textbbox((cx, y), line, font=font, anchor="mt")
            draw.text((cx, y), line, font=font, fill=(15, 15, 15), anchor="mt")
            text_boxes.append([int(tb[0] - 4), int(tb[1] - 4), int(tb[2] + 4), int(tb[3] + 4)])
            y += line_step

    return [x1, y1, x2, y2], text_boxes


def generate_crop_image(
    lines: List[str],
    orientation: str,
    font: ImageFont.FreeTypeFont,
    font_size: int = 34,
) -> Image.Image:
    """Create a clean cropped manga text image for OCR evaluation."""
    if orientation == "vertical":
        max_chars = max(len(l) for l in lines)
        col_step = int(font_size * 1.4)
        char_step = int(font_size * 1.2)
        w = max(96, len(lines) * col_step + 44)
        h = max(120, max_chars * char_step + 44)
    else:
        max_chars = max(len(l) for l in lines)
        w = max(180, max_chars * font_size + 44)
        h = max(84, len(lines) * int(font_size * 1.45) + 36)

    img = Image.new("RGB", (w, h), color=(252, 252, 252))
    draw = ImageDraw.Draw(img)
    cx = w / 2.0
    cy = h / 2.0

    if orientation == "vertical":
        col_step = int(font_size * 1.35)
        char_step = int(font_size * 1.18)
        start_x = cx + (len(lines) - 1) * col_step / 2.0
        for idx, line in enumerate(lines):
            col_cx = start_x - idx * col_step
            top_y = cy - (len(line) * char_step) / 2.0
            _draw_vertical_column(draw, line, col_cx, top_y, font, char_step)
    else:
        line_step = int(font_size * 1.35)
        y = cy - (len(lines) * line_step) / 2.0
        for line in lines:
            draw.text((cx, y), line, font=font, fill=(15, 15, 15), anchor="mt")
            y += line_step

    return img


def generate_manga_page_sample(out_path: Path, font: ImageFont.FreeTypeFont) -> Dict[str, Any]:
    """Generate a 1200x1700 RTL manga page with 4 panels and 6 speech bubbles + ground truth."""
    w, h = 1200, 1700
    img = Image.new("RGB", (w, h), color=(240, 240, 240))
    draw = ImageDraw.Draw(img)

    # Panel frames (subtle gray panel background so bubbles pop realistically)
    panels = [
        (40, 40, 1160, 560),
        (40, 590, 580, 1120),
        (610, 590, 1160, 1120),
        (40, 1150, 1160, 1660),
    ]
    for idx, (px1, py1, px2, py2) in enumerate(panels):
        bg = (225, 228, 232) if idx % 2 == 0 else (232, 230, 224)
        draw.rectangle([px1, py1, px2, py2], fill=bg, outline=(25, 25, 25), width=5)

    # 6 bubbles in RTL reading order
    specs = [
        {"box": (850, 70, 1110, 470), "lines": ["おはよう", "今日も", "頑張ろう！"], "orientation": "vertical", "order": 1},
        {"box": (90, 90, 360, 480), "lines": ["ああ！", "準備は", "できてる"], "orientation": "vertical", "order": 2},
        {"box": (650, 620, 900, 1020), "lines": ["次の試合は", "負けられない"], "orientation": "vertical", "order": 3},
        {"box": (80, 640, 320, 1030), "lines": ["もちろんだ", "全力で行くぞ"], "orientation": "vertical", "order": 4},
        {"box": (830, 1190, 1100, 1590), "lines": ["みんな", "集合だ！"], "orientation": "vertical", "order": 5},
        {"box": (90, 1210, 380, 1590), "lines": ["はい！", "今行きます"], "orientation": "vertical", "order": 6},
    ]

    gt_bubbles: List[Dict[str, Any]] = []
    for sp in specs:
        b_box, t_boxes = _draw_speech_bubble(
            draw, sp["box"], sp["lines"], sp["orientation"], font, font_size=30
        )
        gt_bubbles.append(
            {
                "reading_order": sp["order"],
                "bubble_bbox": b_box,
                "text_boxes": t_boxes,
                "expected_text": "".join(sp["lines"]),
                "lines": sp["lines"],
            }
        )

    img.save(out_path, format="PNG")
    return {
        "image_path": str(out_path.name),
        "width": w,
        "height": h,
        "reading_direction": "rtl",
        "bubbles": gt_bubbles,
    }


def generate_webtoon_sample(out_path: Path, font: ImageFont.FreeTypeFont) -> Dict[str, Any]:
    """
    Generate an 800x10500 vertical webtoon page including a speech bubble
    placed intentionally right across the tile seam (y=1280 and y=2240).
    """
    w, h = 800, 10500
    img = Image.new("RGB", (w, h), color=(244, 244, 246))
    draw = ImageDraw.Draw(img)

    # Draw subtle panel blocks down the webtoon with simple comic background lines (so empty panels don't look like blank balloons)
    for idx, y_top in enumerate(range(80, h - 400, 1100)):
        px1, py1, px2, py2 = 40, y_top, w - 40, y_top + 900
        draw.rectangle([px1, py1, px2, py2], fill=(224, 227, 234), outline=(30, 30, 30), width=4)
        # Subtle horizon / speedlines / ground silhouette
        hy = py1 + int((py2 - py1) * 0.62)
        draw.line([(px1 + 8, hy), (px2 - 8, hy)], fill=(150, 155, 168), width=3)
        for lx in range(px1 + 60, px2 - 40, 90):
            draw.line([(lx, py1 + 20), (lx + (30 if idx % 2 == 0 else -30), hy - 20)], fill=(190, 195, 206), width=2)
        draw.rectangle([px1 + 6, hy + 4, px2 - 6, py2 - 6], fill=(208, 212, 222))

    # Note: default TILE_HEIGHT=1280, TILE_OVERLAP=320 -> seams at y=1280, 2240, 3200, ...
    # Bubble #2 (y=1100..1460) intentionally straddles the first tile cut at y=1280!
    specs = [
        {"box": (440, 180, 720, 560), "lines": ["ここは", "どこだ？"], "orientation": "vertical", "order": 1},
        {"box": (110, 1090, 410, 1470), "lines": ["境界線を", "越えても", "読めるかな"], "orientation": "vertical", "order": 2},
        {"box": (430, 2060, 710, 2430), "lines": ["次のエリアへ", "進もう！"], "orientation": "vertical", "order": 3},
        {"box": (120, 4100, 410, 4490), "lines": ["長い縦読み", "ウェブトゥーン"], "orientation": "vertical", "order": 4},
        {"box": (420, 6800, 710, 7190), "lines": ["メモリ不足に", "ならないぞ"], "orientation": "vertical", "order": 5},
        {"box": (140, 9550, 440, 9940), "lines": ["最後のコマ", "到着した！"], "orientation": "vertical", "order": 6},
    ]

    gt_bubbles: List[Dict[str, Any]] = []
    for sp in specs:
        b_box, t_boxes = _draw_speech_bubble(
            draw, sp["box"], sp["lines"], sp["orientation"], font, font_size=30
        )
        gt_bubbles.append(
            {
                "reading_order": sp["order"],
                "bubble_bbox": b_box,
                "text_boxes": t_boxes,
                "expected_text": "".join(sp["lines"]),
                "lines": sp["lines"],
            }
        )

    img.save(out_path, format="PNG")
    return {
        "image_path": str(out_path.name),
        "width": w,
        "height": h,
        "reading_direction": "rtl",
        "bubbles": gt_bubbles,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Pillow Japanese synthetic manga/webtoon samples.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    out_dir: Path = args.output_dir
    crops_dir = out_dir / "crops"
    out_dir.mkdir(parents=True, exist_ok=True)
    crops_dir.mkdir(parents=True, exist_ok=True)

    font_page = _load_font(30)
    font_crop = _load_font(34)

    manga_meta = generate_manga_page_sample(out_dir / "manga_page_01.png", font_page)
    webtoon_meta = generate_webtoon_sample(out_dir / "webtoon_10500px.png", font_page)

    crop_records: List[Dict[str, Any]] = []
    for item in CROP_TEXTS_32:
        crop_img = generate_crop_image(item["lines"], item["orientation"], font_crop, font_size=34)
        crop_filename = f"{item['id']}.png"
        crop_img.save(crops_dir / crop_filename, format="PNG")
        crop_records.append(
            {
                "id": item["id"],
                "image_path": f"crops/{crop_filename}",
                "expected_text": "".join(item["lines"]),
                "lines": item["lines"],
                "orientation": item["orientation"],
            }
        )

    manifest = {
        "font": "Noto Sans JP (SIL OFL 1.1)",
        "font_license_path": "assets/fonts/OFL.txt",
        "pages": [manga_meta, webtoon_meta],
        "crops": crop_records,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated 2 synthetic pages + {len(crop_records)} OCR crops at {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
