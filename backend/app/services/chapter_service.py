from typing import List
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ConflictError
from app.models.chapter import Chapter
from app.models.page import Page
from app.schemas.chapter import ChapterCreate, ChapterUpdate, ChapterDetailResponse
from app.services.project_service import get_project
from app.storage.paths import get_chapter_dir
from app.storage.file_store import FileStore


def create_chapter(db: Session, project_id: str, data: ChapterCreate) -> Chapter:
    # Ensure project exists
    get_project(db, project_id)

    # Check for duplicate chapter_number
    stmt = select(Chapter).where(
        Chapter.project_id == project_id,
        Chapter.chapter_number == data.chapter_number,
    )
    if db.scalar(stmt):
        raise ConflictError(
            f"Chapter number {data.chapter_number} already exists in project '{project_id}'."
        )

    chapter = Chapter(
        project_id=project_id,
        title=data.title,
        chapter_number=data.chapter_number,
        summary=data.summary,
    )
    db.add(chapter)
    db.commit()
    db.refresh(chapter)
    return chapter


def get_chapters_by_project(db: Session, project_id: str) -> List[Chapter]:
    # Ensure project exists
    get_project(db, project_id)
    stmt = (
        select(Chapter)
        .where(Chapter.project_id == project_id)
        .order_by(Chapter.chapter_number.asc())
    )
    return list(db.scalars(stmt).all())


def get_chapter(db: Session, chapter_id: str) -> Chapter:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise NotFoundError("Chapter", chapter_id)
    return chapter


def get_chapter_detail(db: Session, chapter_id: str) -> ChapterDetailResponse:
    chapter = get_chapter(db, chapter_id)
    count_stmt = select(func.count(Page.id)).where(Page.chapter_id == chapter_id)
    p_count = db.scalar(count_stmt) or 0
    return ChapterDetailResponse(
        id=chapter.id,
        project_id=chapter.project_id,
        title=chapter.title,
        chapter_number=chapter.chapter_number,
        summary=chapter.summary,
        status=chapter.status,
        created_at=chapter.created_at,
        page_count=p_count,
    )


def update_chapter(db: Session, chapter_id: str, data: ChapterUpdate) -> Chapter:
    chapter = get_chapter(db, chapter_id)
    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(chapter, field, value)
    db.commit()
    db.refresh(chapter)
    return chapter


def delete_chapter(db: Session, chapter_id: str, file_store: FileStore) -> None:
    chapter = get_chapter(db, chapter_id)

    # 1. Delete physical chapter directory on disk
    ch_dir = get_chapter_dir(file_store.root_path, chapter.project_id, chapter.chapter_number)
    file_store.delete_directory(ch_dir)

    # 2. Delete database record (cascades to pages, assets, jobs)
    db.delete(chapter)
    db.commit()

