from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.storage.file_store import FileStore
from app.schemas.project import (
    ProjectCreate,
    ProjectUpdate,
    ProjectResponse,
    ProjectDetailResponse,
)
from app.schemas.chapter import ChapterCreate, ChapterResponse
from app.services import project_service, chapter_service

router = APIRouter(prefix="/projects", tags=["projects"])
settings = get_settings()


def get_file_store() -> FileStore:
    return FileStore(settings.STORAGE_ROOT)


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(data: ProjectCreate, db: Session = Depends(get_db)):
    return project_service.create_project(db, data)


@router.get("", response_model=List[ProjectResponse])
def list_projects(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return project_service.get_projects(db, skip=skip, limit=limit)


@router.get("/{id}", response_model=ProjectDetailResponse)
def get_project(id: str, db: Session = Depends(get_db)):
    return project_service.get_project_detail(db, id)


@router.patch("/{id}", response_model=ProjectResponse)
def update_project(id: str, data: ProjectUpdate, db: Session = Depends(get_db)):
    return project_service.update_project(db, id, data)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    project_service.delete_project(db, id, file_store)
    return None


@router.post("/{id}/chapters", response_model=ChapterResponse, status_code=status.HTTP_201_CREATED)
def create_chapter_for_project(id: str, data: ChapterCreate, db: Session = Depends(get_db)):
    return chapter_service.create_chapter(db, id, data)


@router.get("/{id}/chapters", response_model=List[ChapterResponse])
def list_chapters_for_project(id: str, db: Session = Depends(get_db)):
    return chapter_service.get_chapters_by_project(db, id)

