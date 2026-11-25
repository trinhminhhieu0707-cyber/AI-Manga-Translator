import re
from pathlib import Path
from typing import Set

from app.core.exceptions import StorageError

# Windows reserved device names
RESERVED_WINDOWS_NAMES: Set[str] = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

# Characters forbidden in Windows paths
FORBIDDEN_CHARS_PATTERN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(filename: str) -> str:
    """
    Sanitize an untrusted user-supplied filename for display and metadata logging.
    Guarantees no directory components, no control characters, and no reserved Windows device names.
    """
    if not filename:
        return "unnamed_file"

    # Strip any directory traversal components
    clean_name = Path(filename).name

    # Remove null bytes and forbidden characters
    clean_name = FORBIDDEN_CHARS_PATTERN.sub("_", clean_name).strip(". ")

    if not clean_name:
        clean_name = "unnamed_file"

    # Check for reserved Windows names (e.g. CON.png, NUL.jpg)
    stem = Path(clean_name).stem.upper()
    if stem in RESERVED_WINDOWS_NAMES:
        clean_name = f"safe_{clean_name}"

    # Truncate length if overly long
    if len(clean_name) > 200:
        ext = Path(clean_name).suffix
        clean_name = clean_name[:190] + ext

    return clean_name


def resolve_safe_path(target_path: Path, base_dir: Path) -> Path:
    """
    Resolve target_path and strictly verify that it resides within base_dir.
    Raises StorageError if path traversal is detected.
    """
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()

    try:
        # Python 3.9+ is_relative_to
        if not resolved_target.is_relative_to(resolved_base):
            raise StorageError(f"Path traversal detected: {target_path} is outside {base_dir}")
    except ValueError:
        raise StorageError(f"Path traversal detected: {target_path} is outside {base_dir}")

    return resolved_target


def get_project_dir(storage_root: Path, project_id: str) -> Path:
    """storage/projects/{project_id}"""
    target = storage_root / "projects" / project_id
    return resolve_safe_path(target, storage_root)


def get_chapter_dir(storage_root: Path, project_id: str, chapter_number: int) -> Path:
    """storage/projects/{project_id}/chapter_{chapter_number:03d}"""
    proj_dir = get_project_dir(storage_root, project_id)
    target = proj_dir / f"chapter_{chapter_number:03d}"
    return resolve_safe_path(target, storage_root)


def get_page_dir(storage_root: Path, project_id: str, chapter_number: int, page_number: int) -> Path:
    """storage/projects/{project_id}/chapter_{chapter_number:03d}/page_{page_number:04d}"""
    ch_dir = get_chapter_dir(storage_root, project_id, chapter_number)
    target = ch_dir / f"page_{page_number:04d}"
    return resolve_safe_path(target, storage_root)

