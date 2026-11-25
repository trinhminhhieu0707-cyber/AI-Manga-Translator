from fastapi import APIRouter, Body, Depends, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.storage.file_store import FileStore
from app.schemas.job import DetectJobRequest, JobResponse, RetryPageRequest
from app.schemas.page import PageDetailResponse
from app.services import job_service, page_service

router = APIRouter(prefix="/pages", tags=["pages"])
settings = get_settings()


def get_file_store() -> FileStore:
    return FileStore(settings.STORAGE_ROOT)


@router.get("/{id}", response_model=PageDetailResponse)
def get_page(id: str, db: Session = Depends(get_db)):
    return page_service.get_page_detail(db, id)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_page(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    page_service.delete_page(db, id, file_store)
    return None


@router.get("/{id}/image")
def get_page_image(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    page = page_service.get_page(db, id)
    file_path, mime_type = page_service.get_page_image_path(page, file_store)
    return FileResponse(
        path=str(file_path),
        media_type=mime_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/{id}/thumbnail")
def get_page_thumbnail(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    file_path, mime_type = page_service.get_page_thumbnail_path(db, id, file_store)
    return FileResponse(
        path=str(file_path),
        media_type=mime_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/{id}/detect", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def detect_page(
    id: str,
    payload: DetectJobRequest = Body(default_factory=DetectJobRequest),
    db: Session = Depends(get_db),
):
    job = job_service.create_page_detect_job(db, id, payload)
    return job_service._to_job_response(job, db=db)


@router.post("/{id}/retry", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_page(
    id: str,
    payload: RetryPageRequest = Body(default_factory=RetryPageRequest),
    db: Session = Depends(get_db),
):
    job = job_service.retry_page_detect_job(db, id, payload)
    return job_service._to_job_response(job, db=db)

