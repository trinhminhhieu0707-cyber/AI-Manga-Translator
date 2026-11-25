import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import List, Union
from fastapi import UploadFile
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import (
    NotFoundError,
    PayloadTooLargeError,
    FileValidationError,
    StorageError,
)
from app.models.chapter import Chapter
from app.models.page import Page
from app.models.asset import Asset
from app.schemas.page import (
    PageResponse,
    UploadRejectedItem,
    UploadBatchResponse,
)
from app.storage.paths import (
    get_page_dir,
    sanitize_filename,
)
from app.storage.file_store import FileStore
from app.imaging.validate import validate_image_file
from app.imaging.thumbnail import generate_thumbnail
from app.core.logging import get_logger

settings = get_settings()
logger = get_logger("services.upload_service")


def natural_sort_key(s: str) -> List[Union[int, str]]:
    """Sort strings with numbers naturally: e.g. page2 before page10."""
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r"(\d+)", s)]


async def process_chapter_upload(
    db: Session,
    chapter_id: str,
    files: List[UploadFile],
    file_store: FileStore,
) -> UploadBatchResponse:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    if not files:
        raise FileValidationError("No files provided for upload.")

    if len(files) > settings.MAX_FILES_PER_REQUEST:
        raise PayloadTooLargeError(
            f"Exceeded max files per request ({len(files)} > {settings.MAX_FILES_PER_REQUEST})."
        )

    # Natural sorting by original filename
    sorted_files = sorted(files, key=lambda f: natural_sort_key(f.filename or ""))

    # Find highest existing page_number in chapter to sequence sequentially
    current_max_stmt = select(func.max(Page.page_number)).where(Page.chapter_id == chapter_id)
    current_max_page = db.scalar(current_max_stmt) or 0
    next_page_number = current_max_page + 1

    accepted_pages: List[PageResponse] = []
    rejected_items: List[UploadRejectedItem] = []
    created_directories: List[Path] = []
    total_request_bytes = 0

    # Process each uploaded file in a secure temporary staging folder first
    with tempfile.TemporaryDirectory() as staging_dir_str:
        staging_dir = Path(staging_dir_str)

        for upload_file in sorted_files:
            original_display_name = sanitize_filename(upload_file.filename or "unnamed_page")
            staged_file = staging_dir / f"stage_{len(created_directories)}_{original_display_name}"

            # Stream file to disk while enforcing limits
            file_bytes = 0
            file_too_large = False

            with open(staged_file, "wb") as f_out:
                while True:
                    chunk = await upload_file.read(settings.CHUNK_SIZE_BYTES)
                    if not chunk:
                        break
                    file_bytes += len(chunk)
                    total_request_bytes += len(chunk)

                    if file_bytes > settings.MAX_FILE_SIZE_BYTES:
                        file_too_large = True
                        break
                    if total_request_bytes > settings.MAX_REQUEST_SIZE_BYTES:
                        # Exceeded batch limit
                        staged_file.unlink(missing_ok=True)
                        raise PayloadTooLargeError(
                            f"Total request payload exceeded max allowed size of {settings.MAX_REQUEST_SIZE_BYTES} bytes."
                        )

                    f_out.write(chunk)

            if file_too_large:
                staged_file.unlink(missing_ok=True)
                rejected_items.append(
                    UploadRejectedItem(
                        filename=original_display_name,
                        reason=f"File exceeds max size limit of {settings.MAX_FILE_SIZE_BYTES} bytes.",
                        error_code="FILE_TOO_LARGE",
                    )
                )
                continue

            # Validate image format and content integrity using Pillow
            try:
                validated = validate_image_file(
                    staged_file, declared_content_type=upload_file.content_type
                )
            except Exception as exc:
                staged_file.unlink(missing_ok=True)
                err_msg = str(exc)
                logger.warning(f"File '{original_display_name}' rejected: {err_msg}")
                rejected_items.append(
                    UploadRejectedItem(
                        filename=original_display_name,
                        reason=err_msg,
                        error_code="INVALID_IMAGE",
                    )
                )
                continue

            # Target directory for this page:
            # storage/projects/{project_id}/chapter_{chapter_number}/page_{page_number}/
            page_dir = get_page_dir(
                file_store.root_path,
                chapter.project_id,
                chapter.chapter_number,
                next_page_number,
            )
            page_dir.mkdir(parents=True, exist_ok=True)
            created_directories.append(page_dir)

            dest_original_path = page_dir / f"original{validated.extension}"
            dest_thumbnail_path = page_dir / "thumbnail.jpg"

            # Move staged file to target destination
            shutil.move(str(staged_file), str(dest_original_path))

            # Generate thumbnail
            try:
                thumb_w, thumb_h, thumb_size, thumb_checksum = generate_thumbnail(
                    source_path=dest_original_path,
                    dest_path=dest_thumbnail_path,
                    max_edge=settings.THUMBNAIL_MAX_EDGE,
                )
            except Exception as thumb_exc:
                logger.error(f"Failed to generate thumbnail for '{original_display_name}': {thumb_exc}")
                shutil.rmtree(page_dir, ignore_errors=True)
                created_directories.remove(page_dir)
                rejected_items.append(
                    UploadRejectedItem(
                        filename=original_display_name,
                        reason=f"Failed to generate thumbnail: {str(thumb_exc)}",
                        error_code="THUMBNAIL_GENERATION_FAILED",
                    )
                )
                continue

            # Store relative paths in database
            rel_original_path = file_store.to_relative_path(dest_original_path)
            rel_thumbnail_path = file_store.to_relative_path(dest_thumbnail_path)

            page = Page(
                chapter_id=chapter_id,
                page_number=next_page_number,
                original_path=rel_original_path,
                original_filename=original_display_name,
                width=validated.width,
                height=validated.height,
                file_size=validated.file_size,
                checksum=validated.checksum,
                status="pending",
            )
            db.add(page)
            db.flush()  # Generate page.id

            asset = Asset(
                page_id=page.id,
                asset_type="thumbnail",
                file_path=rel_thumbnail_path,
                mime_type="image/jpeg",
                checksum=thumb_checksum,
                version=1,
            )
            db.add(asset)

            accepted_pages.append(
                PageResponse(
                    id=page.id,
                    chapter_id=page.chapter_id,
                    page_number=page.page_number,
                    original_filename=page.original_filename,
                    width=page.width,
                    height=page.height,
                    file_size=page.file_size,
                    checksum=page.checksum,
                    detected_source_language=page.detected_source_language,
                    status=page.status,
                    created_at=page.created_at,
                    thumbnail_url=f"/api/v1/pages/{page.id}/thumbnail",
                    image_url=f"/api/v1/pages/{page.id}/image",
                )
            )

            next_page_number += 1

    # Atomic DB commit with rollback cleanup of written files
    try:
        db.commit()
    except Exception as commit_exc:
        db.rollback()
        # Clean up any created directories on disk so no orphaned files remain
        for d in created_directories:
            shutil.rmtree(d, ignore_errors=True)
        logger.error(f"DB commit failed during upload: {commit_exc}")
        raise StorageError(f"Database error during upload: {str(commit_exc)}")

    return UploadBatchResponse(
        accepted=accepted_pages,
        rejected=rejected_items,
        total_accepted=len(accepted_pages),
        total_rejected=len(rejected_items),
    )

