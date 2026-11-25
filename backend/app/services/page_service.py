from pathlib import Path
from typing import List, Tuple
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, FileValidationError
from app.models.chapter import Chapter
from app.models.page import Page
from app.models.asset import Asset
from app.schemas.page import (
    PageResponse,
    PageDetailResponse,
    AssetResponse,
    ReorderPagesRequest,
)
from app.storage.file_store import FileStore


def _to_page_response(page: Page) -> PageResponse:
    return PageResponse(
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


def get_pages_by_chapter(db: Session, chapter_id: str) -> List[PageResponse]:
    # Ensure chapter exists
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    stmt = select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number.asc())
    pages = db.scalars(stmt).all()
    return [_to_page_response(p) for p in pages]


def get_page(db: Session, page_id: str) -> Page:
    page = db.get(Page, page_id)
    if not page:
        raise NotFoundError("Page", page_id)
    return page


def get_page_detail(db: Session, page_id: str) -> PageDetailResponse:
    page = get_page(db, page_id)
    stmt = select(Asset).where(Asset.page_id == page_id).order_by(Asset.created_at.asc())
    assets = db.scalars(stmt).all()
    asset_responses = [
        AssetResponse(
            id=a.id,
            page_id=a.page_id,
            asset_type=a.asset_type,
            file_path=a.file_path,
            mime_type=a.mime_type,
            checksum=a.checksum,
            version=a.version,
            created_at=a.created_at,
        )
        for a in assets
    ]

    base_resp = _to_page_response(page)
    return PageDetailResponse(
        **base_resp.model_dump(),
        assets=asset_responses,
    )


def delete_page(db: Session, page_id: str, file_store: FileStore) -> None:
    page = get_page(db, page_id)

    # 1. Delete physical directory containing original and assets
    try:
        orig_file = file_store.from_relative_path(page.original_path)
        page_dir = orig_file.parent
        file_store.delete_directory(page_dir)
    except Exception:
        pass

    # 2. Delete database record (cascades to assets, jobs)
    db.delete(page)
    db.commit()


def reorder_pages(
    db: Session, chapter_id: str, request: ReorderPagesRequest
) -> List[PageResponse]:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)

    stmt = select(Page).where(Page.chapter_id == chapter_id)
    existing_pages = {p.id: p for p in db.scalars(stmt).all()}

    if len(request.orders) != len(existing_pages):
        raise FileValidationError(
            f"Reorder count mismatch. Chapter has {len(existing_pages)} pages, received {len(request.orders)}."
        )

    requested_ids = {item.page_id for item in request.orders}
    if requested_ids != set(existing_pages.keys()):
        raise FileValidationError("Invalid page IDs provided in reorder request.")

    new_numbers = [item.page_number for item in request.orders]
    expected_numbers = set(range(1, len(existing_pages) + 1))
    if set(new_numbers) != expected_numbers:
        raise FileValidationError(
            f"Page numbers must form a contiguous sequence from 1 to {len(existing_pages)}."
        )

    # Step 1: Assign temporary negative numbers to avoid unique constraint collisions
    for idx, item in enumerate(request.orders, start=1):
        page = existing_pages[item.page_id]
        page.page_number = -idx
    db.flush()

    # Step 2: Assign target numbers
    for item in request.orders:
        page = existing_pages[item.page_id]
        page.page_number = item.page_number

    db.commit()

    # Return updated list in order
    stmt_sorted = select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number.asc())
    sorted_pages = db.scalars(stmt_sorted).all()
    return [_to_page_response(p) for p in sorted_pages]


def get_page_image_path(page: Page, file_store: FileStore) -> Tuple[Path, str]:
    abs_path = file_store.from_relative_path(page.original_path)
    if not abs_path.exists():
        raise NotFoundError("Image file on disk", page.original_path)

    ext = abs_path.suffix.lower()
    mime_type = "image/png"
    if ext in (".jpg", ".jpeg"):
        mime_type = "image/jpeg"
    elif ext == ".webp":
        mime_type = "image/webp"

    return abs_path, mime_type


def get_page_thumbnail_path(db: Session, page_id: str, file_store: FileStore) -> Tuple[Path, str]:
    page = get_page(db, page_id)
    stmt = select(Asset).where(Asset.page_id == page_id, Asset.asset_type == "thumbnail")
    thumb_asset = db.scalar(stmt)
    if not thumb_asset:
        raise NotFoundError("Thumbnail asset", page_id)

    abs_path = file_store.from_relative_path(thumb_asset.file_path)
    if not abs_path.exists():
        raise NotFoundError("Thumbnail file on disk", thumb_asset.file_path)

    return abs_path, thumb_asset.mime_type

