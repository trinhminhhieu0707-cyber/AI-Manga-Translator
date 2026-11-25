from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.schemas.bubble import (
    BubbleCreateRequest,
    BubbleOCRUpdateRequest,
    BubbleReorderRequest,
    BubbleResponse,
    BubbleUpdateRequest,
    OCRResultResponse,
    PageBubblesResponse,
)
from app.services import bubble_service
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

