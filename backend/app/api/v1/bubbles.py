from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.schemas.bubble import (
    BubbleBatchIgnoreRequest,
    BubbleBatchReviewRequest,
    BubbleBatchTypeRequest,
    BubbleCreateRequest,
    BubbleOCRUpdateRequest,
    BubbleReorderRequest,
    BubbleResponse,
    BubbleSuggestionActionRequest,
    BubbleUpdateRequest,
    OCRResultResponse,
    PageBubblesResponse,
)
from app.schemas.job import JobResponse
from app.services import bubble_service, job_service
from app.storage.file_store import FileStore

router = APIRouter(tags=["bubbles"])
settings = get_settings()


def get_file_store() -> FileStore:
    return FileStore(settings.STORAGE_ROOT)


@router.get("/pages/{id}/bubbles", response_model=PageBubblesResponse)
def list_page_bubbles(id: str, db: Session = Depends(get_db)):
    return bubble_service.get_page_bubbles(db, id)


@router.post("/pages/{id}/bubbles", response_model=BubbleResponse, status_code=status.HTTP_201_CREATED)
def create_page_bubble(
    id: str,
    payload: BubbleCreateRequest,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    return bubble_service.create_manual_bubble(db, id, payload, file_store=file_store)


@router.put("/bubbles/{id}", response_model=BubbleResponse)
@router.patch("/bubbles/{id}", response_model=BubbleResponse)
def update_bubble(
    id: str,
    payload: BubbleUpdateRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.update_bubble(db, id, payload)


@router.delete("/bubbles/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bubble(id: str, db: Session = Depends(get_db)):
    bubble_service.delete_bubble(db, id)
    return None


@router.put("/bubbles/{id}/ocr", response_model=OCRResultResponse)
def update_bubble_ocr(
    id: str,
    payload: BubbleOCRUpdateRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.update_bubble_ocr(db, id, payload)


@router.put("/ocr-results/{id}", response_model=OCRResultResponse)
def update_ocr_result(
    id: str,
    payload: BubbleOCRUpdateRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.update_ocr_result_by_id(db, id, payload)


@router.post("/bubbles/{id}/ocr/rerun", response_model=BubbleResponse)
def rerun_bubble_ocr(
    id: str,
    db: Session = Depends(get_db),
    file_store: FileStore = Depends(get_file_store),
):
    return bubble_service.rerun_bubble_ocr(db, id, file_store)


@router.patch("/pages/{id}/bubbles/reorder", response_model=PageBubblesResponse)
def reorder_page_bubbles(
    id: str,
    payload: BubbleReorderRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.reorder_page_bubbles(db, id, payload)


@router.patch("/pages/{id}/bubbles/batch", response_model=PageBubblesResponse)
def batch_ignore_page_bubbles(
    id: str,
    payload: BubbleBatchIgnoreRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.batch_ignore_page_bubbles(db, id, payload)


@router.patch("/pages/{id}/bubbles/batch-type", response_model=PageBubblesResponse)
def batch_update_page_bubble_types(
    id: str,
    payload: BubbleBatchTypeRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.batch_update_bubble_types(db, id, payload)


@router.patch("/pages/{id}/bubbles/batch-review", response_model=PageBubblesResponse)
def batch_review_page_bubbles(
    id: str,
    payload: BubbleBatchReviewRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.batch_review_bubbles(db, id, payload)


@router.patch("/pages/{id}/bubbles/suggestions", response_model=PageBubblesResponse)
def handle_page_bubble_suggestions(
    id: str,
    payload: BubbleSuggestionActionRequest,
    db: Session = Depends(get_db),
):
    return bubble_service.handle_page_suggestions(db, id, payload)


@router.post("/bubbles/{id}/detach-bubble", response_model=BubbleResponse)
def detach_bubble_from_frame(
    id: str,
    db: Session = Depends(get_db),
):
    return bubble_service.detach_bubble_from_frame(db, id)


@router.post("/bubbles/{id}/attach-bubble", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def attach_bubble_to_detected_frame(
    id: str,
    db: Session = Depends(get_db),
):
    job = job_service.create_attach_bubble_job(db, id)
    return job_service._to_job_response(job, db=db)


@router.post("/pages/{id}/bubbles/attach-bubbles", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
def attach_page_bubbles_to_detected_frames(
    id: str,
    db: Session = Depends(get_db),
):
    job = job_service.create_page_attach_bubbles_job(db, id)
    return job_service._to_job_response(job, db=db)

