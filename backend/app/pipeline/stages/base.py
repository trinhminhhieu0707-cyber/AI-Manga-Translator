"""Shared stage helpers for ProcessingRun recording and input_hash cache lookups."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.processing_run import ProcessingRun


def get_latest_stage_run(
    db: Session,
    page_id: str,
    stage_name: str,
) -> Optional[ProcessingRun]:
    stmt = (
        select(ProcessingRun)
        .where(
            ProcessingRun.page_id == page_id,
            ProcessingRun.stage_name == stage_name,
        )
        .order_by(ProcessingRun.completed_at.desc(), ProcessingRun.started_at.desc())
        .limit(1)
    )
    return db.scalar(stmt)


def is_stage_cache_hit(
    db: Session,
    page_id: str,
    stage_name: str,
    input_hash: str,
    provider: Optional[str],
    provider_version: Optional[str],
) -> Optional[ProcessingRun]:
    latest = get_latest_stage_run(db, page_id, stage_name)
    if not latest:
        return None
    if latest.status not in ("completed", "cached"):
        return None
    if latest.input_hash != input_hash:
        return None
    if latest.provider != provider or latest.provider_version != provider_version:
        return None
    return latest


def record_stage_run(
    db: Session,
    job_id: Optional[str],
    page_id: str,
    stage_name: str,
    status: str,
    input_hash: str,
    provider: Optional[str],
    provider_version: Optional[str],
    output_ref: Optional[str] = None,
    error_message: Optional[str] = None,
    started_at: Optional[datetime] = None,
    completed_at: Optional[datetime] = None,
) -> ProcessingRun:
    now = utc_now()
    run = ProcessingRun(
        job_id=job_id,
        page_id=page_id,
        stage_name=stage_name,
        status=status,
        input_hash=input_hash,
        provider=provider,
        provider_version=provider_version,
        output_ref=output_ref,
        error_message=error_message,
        started_at=started_at or now,
        completed_at=completed_at or now,
    )
    db.add(run)
    db.flush()
    return run

