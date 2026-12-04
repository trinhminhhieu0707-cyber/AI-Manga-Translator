from fastapi import APIRouter, Body, Depends, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.storage.file_store import FileStore
from app.schemas.inpaint import (
    InpaintJobRequest,
    InpaintRestoreRequest,
    PageInpaintInfoResponse,
)
from app.schemas.job import DetectJobRequest, JobResponse, RetryPageRequest
from app.schemas.page import PageDetailResponse
from app.services import inpaint_service, job_service, page_service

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


@router.post("/{id}/inpaint", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def inpaint_page(
    id: str,
    payload: InpaintJobRequest = Body(default_factory=InpaintJobRequest),
    db: Session = Depends(get_db),
):
    job = job_service.create_page_inpaint_job(db, id, payload)
    return job_service._to_job_response(job, db=db)


@router.get("/{id}/inpainted")
def get_page_inpainted_image(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    file_path, mime_type, asset = inpaint_service.get_page_inpainted_asset_path(db, id, file_store)
    return FileResponse(
        path=str(file_path),
        media_type=mime_type,
        headers={
            "ETag": f'"{asset.checksum}"',
            "Cache-Control": "private, max-age=0, must-revalidate",
        },
    )


@router.get("/{id}/mask")
def get_page_mask_image(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    file_path, mime_type, asset = inpaint_service.get_page_mask_asset_path(db, id, file_store)
    return FileResponse(
        path=str(file_path),
        media_type=mime_type,
        headers={
            "ETag": f'"{asset.checksum}"',
            "Cache-Control": "private, max-age=0, must-revalidate",
        },
    )


@router.get("/{id}/inpaint/info", response_model=PageInpaintInfoResponse)
def get_page_inpaint_info(
    id: str,
    db: Session = Depends(get_db),
):
    return inpaint_service.get_page_inpaint_info(db, id)


@router.post("/{id}/inpaint/restore", response_model=PageInpaintInfoResponse)
def restore_page_inpaint(
    id: str,
    payload: InpaintRestoreRequest = Body(default_factory=InpaintRestoreRequest),
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    return inpaint_service.restore_page_inpaint(
        db,
        id,
        file_store,
        purge_files=payload.purge_files,
    )


@router.post("/{id}/bubbles/{bubble_id}/inpaint/restore", response_model=PageInpaintInfoResponse)
def restore_single_bubble_inpaint(
    id: str,
    bubble_id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    return inpaint_service.restore_single_bubble_inpaint(
        db=db,
        page_id=id,
        bubble_id=bubble_id,
        file_store=file_store,
    )

