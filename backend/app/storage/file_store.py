import os
import shutil
from pathlib import Path
from typing import BinaryIO, Union

from app.core.exceptions import StorageError
from app.storage.paths import resolve_safe_path


class FileStore:
    def __init__(self, root_path: Path):
        self.root_path = root_path.resolve()
        self.root_path.mkdir(parents=True, exist_ok=True)

    def to_relative_path(self, full_path: Path) -> str:
        """Convert an absolute path within storage to a relative forward-slash string."""
        resolved = resolve_safe_path(full_path, self.root_path)
        rel = resolved.relative_to(self.root_path)
        return rel.as_posix()

    def from_relative_path(self, rel_path: str) -> Path:
        """Resolve a relative forward-slash string path securely within storage."""
        target = self.root_path / rel_path
        return resolve_safe_path(target, self.root_path)

    def write_bytes(self, dest_path: Path, data: bytes) -> Path:
        """Safely write raw bytes to a target destination."""
        resolved = resolve_safe_path(dest_path, self.root_path)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_bytes(data)
        return resolved

    def save_stream(self, dest_path: Path, stream: BinaryIO, chunk_size: int = 64 * 1024) -> int:
        """Save an incoming binary stream to dest_path using chunked writes. Returns byte count."""
        resolved = resolve_safe_path(dest_path, self.root_path)
        resolved.parent.mkdir(parents=True, exist_ok=True)

        bytes_written = 0
        with open(resolved, "wb") as f:
            while True:
                chunk = stream.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                bytes_written += len(chunk)
        return bytes_written

    def delete_file(self, file_path: Path) -> bool:
        """Safely delete a single file within storage."""
        if not file_path.exists():
            return False
        resolved = resolve_safe_path(file_path, self.root_path)
        if resolved.is_file():
            resolved.unlink(missing_ok=True)
            return True
        return False

    def delete_directory(self, dir_path: Path) -> bool:
        """Safely delete a directory and its entire subtree within storage."""
        if not dir_path.exists():
            return False
        resolved = resolve_safe_path(dir_path, self.root_path)
        if resolved.is_dir():
            shutil.rmtree(resolved, ignore_errors=True)
            return True
        return False

