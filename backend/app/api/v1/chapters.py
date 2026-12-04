from typing import List
from fastapi import APIRouter, Depends, UploadFile, File, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.storage.file_store import FileStore
from app.schemas.chapter import ChapterUpdate, ChapterResponse, ChapterDetailResponse
from app.schemas.inpaint import InpaintChapterJobRequest
from app.schemas.page import PageResponse, ReorderPagesRequest, UploadBatchResponse
from app.schemas.job import JobResponse, DemoJobCreate, DetectJobRequest
from app.services import chapter_service, upload_service, page_service, job_service

router = APIRouter(prefix="/chapters", tags=["chapters"])
settings = get_settings()


def get_file_store() -> FileStore:
    return FileStore(settings.STORAGE_ROOT)


@router.get("/{id}", response_model=ChapterDetailResponse)
def get_chapter(id: str, db: Session = Depends(get_db)):
    return chapter_service.get_chapter_detail(db, id)


@router.patch("/{id}", response_model=ChapterResponse)
def update_chapter(id: str, data: ChapterUpdate, db: Session = Depends(get_db)):
    return chapter_service.update_chapter(db, id, data)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chapter(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    chapter_service.delete_chapter(db, id, file_store)
    return None


@router.post("/{id}/upload", response_model=UploadBatchResponse, status_code=status.HTTP_200_OK)
async def upload_chapter_pages(
    id: str,
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    return await upload_service.process_chapter_upload(db, id, files, file_store)


@router.get("/{id}/pages", response_model=List[PageResponse])
def list_chapter_pages(id: str, db: Session = Depends(get_db)):
    return page_service.get_pages_by_chapter(db, id)


@router.patch("/{id}/pages/reorder", response_model=List[PageResponse])
def reorder_chapter_pages(
    id: str,
    request: ReorderPagesRequest,
    db: Session = Depends(get_db),
):
    return page_service.reorder_pages(db, id, request)


@router.post("/{id}/jobs/demo", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def trigger_demo_job(
    id: str,
    payload: DemoJobCreate = DemoJobCreate(),
    db: Session = Depends(get_db),
):
    """
    [DEMO / SIMULATED - NOT AI]
    Create a demo job in PENDING state in SQLite queue.
    The dedicated worker process polls the queue, claims the job atomically,
    and executes stages while writing updates exclusively to the database.
    """
    job = job_service.create_demo_job(db, id)
    return job_service._to_job_response(job, db=db)


@router.post("/{id}/detect", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def detect_chapter(
    id: str,
    payload: DetectJobRequest = DetectJobRequest(),
    db: Session = Depends(get_db),
):
    job = job_service.create_chapter_detect_job(db, id, payload)
    return job_service._to_job_response(job, db=db)


@router.post("/{id}/inpaint", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def inpaint_chapter(
    id: str,
    payload: InpaintChapterJobRequest = InpaintChapterJobRequest(),
    db: Session = Depends(get_db),
):
    job = job_service.create_chapter_inpaint_job(db, id, payload)
    return job_service._to_job_response(job, db=db)

