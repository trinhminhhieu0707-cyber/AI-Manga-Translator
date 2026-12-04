from typing import List, Optional
from sqlalchemy import select, func, update
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.base import utc_now
from app.models.project import Project
from app.models.chapter import Chapter
from app.models.page import Page
from app.models.processing_run import ProcessingRun
from app.schemas.project import ProjectCreate, ProjectUpdate, ProjectDetailResponse
from app.storage.paths import get_project_dir
from app.storage.file_store import FileStore


def create_project(db: Session, data: ProjectCreate) -> Project:
    project = Project(
        title=data.title,
        description=data.description,
        source_language=data.source_language,
        target_language=data.target_language,
        reading_direction=data.reading_direction,
        translation_style=data.translation_style,
        character_notes=data.character_notes,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def get_projects(db: Session, skip: int = 0, limit: int = 100) -> List[Project]:
    stmt = select(Project).order_by(Project.created_at.desc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def get_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("Project", project_id)
    return project


def get_project_detail(db: Session, project_id: str) -> ProjectDetailResponse:
    project = get_project(db, project_id)
    count_stmt = select(func.count(Chapter.id)).where(Chapter.project_id == project_id)
    ch_count = db.scalar(count_stmt) or 0
    return ProjectDetailResponse(
        id=project.id,
        title=project.title,
        description=project.description,
        source_language=project.source_language,
        target_language=project.target_language,
        reading_direction=project.reading_direction,
        translation_style=project.translation_style,
        character_notes=project.character_notes,
        status=project.status,
        created_at=project.created_at,
        updated_at=project.updated_at,
        chapter_count=ch_count,
    )


def update_project(db: Session, project_id: str, data: ProjectUpdate) -> Project:
    project = get_project(db, project_id)
    old_source_lang = project.source_language
    old_target_lang = project.target_language
    old_style = project.translation_style
    old_notes = project.character_notes

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(project, field, value)

    source_changed = project.source_language != old_source_lang
    translation_context_changed = (
        project.target_language != old_target_lang
        or project.translation_style != old_style
        or project.character_notes != old_notes
    )
    if source_changed or translation_context_changed:
        page_ids = list(
            db.scalars(
                select(Page.id)
                .join(Chapter, Page.chapter_id == Chapter.id)
                .where(Chapter.project_id == project_id)
            ).all()
        )
        if page_ids:
            stages_to_invalidate = (
                ["ocr", "translation", "typesetting"]
                if source_changed
                else ["translation", "typesetting"]
            )
            db.execute(
                update(ProcessingRun)
                .where(
                    ProcessingRun.page_id.in_(page_ids),
                    ProcessingRun.stage_name.in_(stages_to_invalidate),
                    ProcessingRun.status.in_(["completed", "cached"]),
                )
                .values(status="invalidated")
            )
        from app.services.translation_service import mark_project_translations_stale
        mark_project_translations_stale(db, project_id)
        project.updated_at = utc_now()

    db.commit()
    db.refresh(project)
    return project


def delete_project(db: Session, project_id: str, file_store: FileStore) -> None:
    project = get_project(db, project_id)

    # 1. Delete physical directory on disk
    project_dir = get_project_dir(file_store.root_path, project_id)
    file_store.delete_directory(project_dir)

    # 2. Delete database record (cascades to chapters, pages, assets, jobs)
    db.delete(project)
    db.commit()

