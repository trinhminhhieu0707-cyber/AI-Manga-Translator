import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Set
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import get_settings
from app.core.exceptions import FileValidationError, UnsupportedMediaTypeError

settings = get_settings()

# Set safe pixel limit to allow tall webtoons while stopping giant decompression bombs
Image.MAX_IMAGE_PIXELS = settings.MAX_IMAGE_PIXELS

ALLOWED_MIME_TYPES: Set[str] = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
}

ALLOWED_EXTENSIONS: Set[str] = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
}

ALLOWED_PIL_FORMATS: Set[str] = {
    "PNG",
    "JPEG",
    "WEBP",
}


@dataclass
class ValidatedImage:
    width: int
    height: int
    format: str
    mime_type: str
    file_size: int
    checksum: str
    extension: str


def compute_sha256(file_path: Path, chunk_size: int = 64 * 1024) -> str:
    """Compute SHA-256 hash of a file streaming in chunks."""
    sha = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            sha.update(chunk)
    return sha.hexdigest()


def validate_image_file(file_path: Path, declared_content_type: Optional[str] = None) -> ValidatedImage:
    """
    Validate that a file is truly a valid PNG, JPEG, or WEBP image.
    1. Checks file extension.
    2. Checks declared MIME type if provided.
    3. Uses Pillow `img.verify()` to verify binary integrity.
    4. Re-opens image to inspect real format, apply EXIF orientation transpose, and read true dimensions.
    5. Computes SHA-256 checksum and file size.
    """
    if not file_path.exists() or not file_path.is_file():
        raise FileValidationError(f"File not found: {file_path}")

    ext = file_path.suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedMediaTypeError(
            f"Extension '{ext}' is not supported. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    if declared_content_type and declared_content_type.lower() not in ALLOWED_MIME_TYPES:
        raise UnsupportedMediaTypeError(
            f"Content-Type '{declared_content_type}' is not supported. Allowed: {', '.join(sorted(ALLOWED_MIME_TYPES))}"
        )

    file_size = file_path.stat().st_size
    if file_size == 0:
        raise FileValidationError("Image file is empty (0 bytes).")

    # Step 1: Verify raw integrity
    try:
        with Image.open(file_path) as img:
            img.verify()
    except (UnidentifiedImageError, SyntaxError, OSError, ValueError) as e:
        raise FileValidationError(f"Corrupt or non-image content: {str(e)}")

    # Step 2: Re-open image (required after verify()) to read metadata & dimensions
    try:
        with Image.open(file_path) as img:
            real_format = img.format
            if not real_format or real_format.upper() not in ALLOWED_PIL_FORMATS:
                raise UnsupportedMediaTypeError(
                    f"Image format '{real_format}' is not allowed. Only PNG, JPEG, and WEBP are supported."
                )

            # Apply EXIF orientation transpose so dimensions reflect displayed orientation
            transposed = ImageOps.exif_transpose(img)
            width, height = transposed.size

            if width <= 0 or height <= 0:
                raise FileValidationError(f"Invalid image dimensions: {width}x{height}")

            mime_map = {
                "PNG": "image/png",
                "JPEG": "image/jpeg",
                "WEBP": "image/webp",
            }
            mime_type = mime_map.get(real_format.upper(), "image/png")
    except (UnidentifiedImageError, SyntaxError, OSError, ValueError) as e:
        raise FileValidationError(f"Failed to read image structure: {str(e)}")

    checksum = compute_sha256(file_path)

    # Standardize extension
    std_ext = ".jpg" if ext in {".jpeg", ".jpg"} else ext

    return ValidatedImage(
        width=width,
        height=height,
        format=real_format.upper(),
        mime_type=mime_type,
        file_size=file_size,
        checksum=checksum,
        extension=std_ext,
    )

