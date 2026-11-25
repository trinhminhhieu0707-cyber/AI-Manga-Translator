import hashlib
from pathlib import Path
from typing import Tuple
from PIL import Image, ImageOps

from app.config import get_settings
from app.imaging.validate import compute_sha256

settings = get_settings()


def generate_thumbnail(
    source_path: Path,
    dest_path: Path,
    max_edge: int = 480,
    quality: int = 85,
) -> Tuple[int, int, int, str]:
    """
    Generate a thumbnail maintaining aspect ratio with max_edge constraint.
    Saves as an optimized JPEG.
    Handles tall webtoon pages efficiently without high memory pressure.
    Returns (thumb_width, thumb_height, thumb_size_bytes, sha256_checksum).
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(source_path) as img:
        # Transpose according to EXIF if present
        img = ImageOps.exif_transpose(img)

        orig_w, orig_h = img.size

        # Calculate thumbnail dimensions
        if orig_w > orig_h:
            thumb_w = min(orig_w, max_edge)
            thumb_h = max(1, int(orig_h * (thumb_w / orig_w)))
        else:
            thumb_h = min(orig_h, max_edge)
            thumb_w = max(1, int(orig_w * (thumb_h / orig_h)))

        # Use draft() if available for JPEG to avoid full decode, then resize
        img.thumbnail((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        actual_w, actual_h = img.size

        # Ensure RGB mode for JPEG format
        if img.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            final_img = background
        elif img.mode != "RGB":
            final_img = img.convert("RGB")
        else:
            final_img = img

        final_img.save(dest_path, format="JPEG", quality=quality, optimize=True)

    file_size = dest_path.stat().st_size
    checksum = compute_sha256(dest_path)

    return actual_w, actual_h, file_size, checksum

