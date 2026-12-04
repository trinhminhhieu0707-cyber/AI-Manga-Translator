"""
================================================================================
PIPELINE WORKER - DEDICATED BACKGROUND PROCESS (SPEC V3 COMPLIANT)
================================================================================
- Polls SQLite queue for PENDING jobs ('demo', 'detect_page', 'detect_chapter').
- Claims jobs ATOMICALLY using conditional UPDATE to prevent multi-worker collisions.
- Keeps loaded AI models warm in memory (lazy-loaded on first real job).
- Emits periodic heartbeats (every 3s) during execution so Reaper never kills
  long CPU inference jobs.
- Checks for cancellation between stages and pages without overwriting CANCELLED.
- ONLY WRITES TO DB (no WebSocket logic in worker; WebSocket reads from DB).
================================================================================
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from typing import Optional, Sequence
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import get_logger, setup_logging
from app.models.base import utc_now
from app.models.job import ProcessingJob
from app.models.page import Page
from app.pipeline.orchestrator import (
    JobCancelledException,
    run_page_detect_pipeline,
    run_page_inpaint_pipeline,
)
from app.services.reaper_service import update_worker_heartbeat

logger = get_logger("pipeline.worker")
settings = get_settings()

DEMO_STAGES = [
    ("DEMO_STAGE_1_PREPROCESSING", 25, "Simulating image normalization and tiling"),
    ("DEMO_STAGE_2_TEXT_DETECTION", 50, "Simulating bubble/text region detection"),
    ("DEMO_STAGE_3_TRANSLATION", 75, "Simulating context-aware translation"),
    ("DEMO_STAGE_4_TYPESETTING", 100, "Simulating typography and export"),
]

SUPPORTED_TOP_LEVEL_JOB_TYPES = (
    "demo",
    "detect_page",
    "detect_chapter",
    "inpaint_page",
    "inpaint_chapter",
    "translate_page",
    "translate_chapter",
    "attach_bubbles",
)


class JobHeartbeatThread(threading.Thread):
    """
    Background thread that continuously updates processing_jobs.updated_at
    every few seconds while a stage is executing.
    Guarantees the Reaper does not kill a running job whose stages take long on CPU.
    """

    def __init__(
        self,
        job_id: str,
        interval: float = 3.0,
        parent_job_id: Optional[str] = None,
    ):
        super().__init__(daemon=True, name=f"JobHeartbeat-{job_id[:8]}")
        self.job_id = job_id
        self.parent_job_id = parent_job_id
        self.interval = interval
        self.stop_event = threading.Event()

    def run(self) -> None:
        ids_to_pulse = [self.job_id]
        if self.parent_job_id:
            ids_to_pulse.append(self.parent_job_id)

        while not self.stop_event.wait(self.interval):
            try:
                with SessionLocal() as db:
                    stmt = (
                        update(ProcessingJob)
                        .where(
                            ProcessingJob.id.in_(ids_to_pulse),
                            ProcessingJob.status == "running",
                        )
                        .values(updated_at=utc_now())
                    )
                    db.execute(stmt)
                    db.commit()
            except Exception as e:
                logger.warning(
                    f"[HEARTBEAT ERROR] Failed to pulse heartbeat for job {self.job_id}: {e}"
                )

    def stop(self) -> None:
        self.stop_event.set()


def claim_next_pending_job(
    db: Session,
    job_type: Optional[str] = None,
    job_types: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """
    Atomically find and claim a pending job using conditional UPDATE.
    Guarantees two concurrent workers will NEVER claim the same job.
    """
    if job_type is not None:
        type_filter = ProcessingJob.job_type == job_type
    elif job_types is not None:
        type_filter = ProcessingJob.job_type.in_(list(job_types))
    else:
        type_filter = ProcessingJob.job_type.in_(list(SUPPORTED_TOP_LEVEL_JOB_TYPES))

    stmt = (
        select(ProcessingJob.id)
        .where(ProcessingJob.status == "pending", type_filter)
        .order_by(ProcessingJob.created_at.asc())
        .limit(1)
    )
    pending_id = db.scalar(stmt)
    if not pending_id:
        return None

    update_stmt = (
        update(ProcessingJob)
        .where(
            ProcessingJob.id == pending_id,
            ProcessingJob.status == "pending",
        )
        .values(
            status="running",
            progress=0,
            current_stage="INITIALIZING",
            updated_at=utc_now(),
        )
    )
    result = db.execute(update_stmt)
    db.commit()

    if result.rowcount == 1:
        logger.info(f"[WORKER] Successfully claimed job {pending_id} atomically.")
        return pending_id

    logger.debug(f"[WORKER] Race condition: job {pending_id} claimed by another worker.")
    return None


def _is_job_cancelled(job_id: str) -> bool:
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        return job is None or job.status == "cancelled"


def _update_running_job_progress(job_id: str, stage: str, progress: int) -> bool:
    with SessionLocal() as db:
        stmt = (
            update(ProcessingJob)
            .where(
                ProcessingJob.id == job_id,
                ProcessingJob.status == "running",
            )
            .values(
                current_stage=stage,
                progress=progress,
                updated_at=utc_now(),
            )
        )
        res = db.execute(stmt)
        db.commit()
        return res.rowcount == 1


def process_single_demo_job(job_id: str, stage_delay_seconds: float = 0.5) -> bool:
    """Execute simulated demo stages for M1 backward compatibility."""
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job or job.status != "running":
            logger.warning(
                f"[WORKER] Job {job_id} not in running state (status={getattr(job, 'status', None)})."
            )
            return False

    logger.info(f"[DEMO / SIMULATED - NOT AI] Running demo job {job_id}")
    hb_thread = JobHeartbeatThread(
        job_id, interval=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS
    )
    hb_thread.start()

    try:
        for stage_name, progress_val, stage_desc in DEMO_STAGES:
            if _is_job_cancelled(job_id):
                logger.info(f"[WORKER] Job {job_id} was cancelled before {stage_name}. Halting.")
                return False

            time.sleep(stage_delay_seconds)

            if not _update_running_job_progress(job_id, stage_name, progress_val):
                logger.info(
                    f"[WORKER] Job {job_id} status changed externally during {stage_name}. Stopping."
                )
                return False

            logger.info(
                f"[DEMO / SIMULATED - NOT AI] Job {job_id}: {stage_name} ({progress_val}%) - {stage_desc}"
            )

        with SessionLocal() as db:
            complete_stmt = (
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="completed",
                    current_stage="DEMO_SIMULATED_FINISHED",
                    progress=100,
                    updated_at=utc_now(),
                )
            )
            res = db.execute(complete_stmt)
            db.commit()
            return res.rowcount == 1
    finally:
        hb_thread.stop()
        hb_thread.join(timeout=1.0)


def process_single_detect_page_job(job_id: str) -> bool:
    """Execute real M2a detection + OCR + reading order pipeline for one page job."""
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job or job.status != "running" or not job.page_id:
            return False
        page_id = job.page_id
        parent_job_id = job.parent_job_id
        params = dict(job.params or {})

    hb_thread = JobHeartbeatThread(
        job_id,
        interval=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS,
        parent_job_id=parent_job_id,
    )
    hb_thread.start()

    try:
        def check_cancelled() -> bool:
            if _is_job_cancelled(job_id):
                return True
            if parent_job_id and _is_job_cancelled(parent_job_id):
                return True
            return False

        def on_progress(stage: str, pct: int) -> None:
            _update_running_job_progress(job_id, stage, pct)

        with SessionLocal() as db:
            run_page_detect_pipeline(
                db=db,
                page_id=page_id,
                job_id=job_id,
                force=bool(params.get("force", False)),
                source_language=params.get("source_language"),
                detection_provider_name=params.get("detection_provider"),
                ocr_provider_name=params.get("ocr_provider"),
                preserve_manual=bool(params.get("preserve_manual", True)),
                check_cancelled=check_cancelled,
                progress_callback=on_progress,
            )

        with SessionLocal() as db:
            complete_stmt = (
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="completed",
                    current_stage="DETECT_FINISHED",
                    progress=100,
                    updated_at=utc_now(),
                )
            )
            res = db.execute(complete_stmt)
            db.commit()
            return res.rowcount == 1

    except JobCancelledException:
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(status="cancelled", current_stage="CANCELLED", updated_at=utc_now())
            )
            db.commit()
        return False

    except Exception as exc:
        logger.error(f"[WORKER] Page detect job {job_id} (page={page_id}) failed: {exc}", exc_info=True)
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="failed",
                    current_stage="FAILED",
                    error_message=str(exc),
                    updated_at=utc_now(),
                )
            )
            db.commit()
        return False

    finally:
        hb_thread.stop()
        hb_thread.join(timeout=1.0)


def _process_chapter_child_jobs(
    parent_job_id: str,
    child_runner,
    *,
    finished_stage: str,
    partial_stage: str,
) -> bool:
    """
    Execute child page jobs sequentially for a chapter.
    Guarantees one failing page NEVER aborts remaining pages in the chapter.
    """
    with SessionLocal() as db:
        parent = db.get(ProcessingJob, parent_job_id)
        if not parent or parent.status != "running":
            return False

        stmt = (
            select(ProcessingJob)
            .outerjoin(Page, ProcessingJob.page_id == Page.id)
            .where(ProcessingJob.parent_job_id == parent_job_id)
            .order_by(Page.page_number.asc(), ProcessingJob.created_at.asc())
        )
        child_jobs = list(db.scalars(stmt).all())
        child_ids = [c.id for c in child_jobs]

    if not child_ids:
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(ProcessingJob.id == parent_job_id, ProcessingJob.status == "running")
                .values(
                    status="failed",
                    current_stage="FAILED",
                    error_message="Chapter has no page jobs to process.",
                    updated_at=utc_now(),
                )
            )
            db.commit()
        return False

    hb_thread = JobHeartbeatThread(
        parent_job_id, interval=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS
    )
    hb_thread.start()

    total = len(child_ids)
    succeeded = 0
    failed_pages: list[str] = []

    try:
        for idx, child_id in enumerate(child_ids, start=1):
            if _is_job_cancelled(parent_job_id):
                logger.info(f"[WORKER] Chapter job {parent_job_id} cancelled before page {idx}/{total}.")
                with SessionLocal() as db:
                    db.execute(
                        update(ProcessingJob)
                        .where(
                            ProcessingJob.parent_job_id == parent_job_id,
                            ProcessingJob.status == "pending",
                        )
                        .values(status="cancelled", current_stage="CANCELLED", updated_at=utc_now())
                    )
                    db.commit()
                return False

            # Claim child job atomically
            with SessionLocal() as db:
                res = db.execute(
                    update(ProcessingJob)
                    .where(
                        ProcessingJob.id == child_id,
                        ProcessingJob.status == "pending",
                    )
                    .values(
                        status="running",
                        current_stage="INITIALIZING",
                        progress=0,
                        updated_at=utc_now(),
                    )
                )
                db.commit()
                if res.rowcount != 1:
                    continue
                child_obj = db.get(ProcessingJob, child_id)
                child_page_id = child_obj.page_id if child_obj else "?"

            _update_running_job_progress(
                parent_job_id,
                f"PAGE_{idx}_OF_{total}",
                int(((idx - 1) / total) * 100),
            )

            ok = child_runner(child_id)
            if ok:
                succeeded += 1
            else:
                if _is_job_cancelled(parent_job_id):
                    return False
                failed_pages.append(str(child_page_id))

            _update_running_job_progress(
                parent_job_id,
                f"PAGE_{idx}_OF_{total}_DONE",
                int((idx / total) * 100),
            )

        with SessionLocal() as db:
            if succeeded == 0 and failed_pages:
                final_status = "failed"
                final_stage = "FAILED"
                err_msg = f"All {len(failed_pages)} page(s) failed: {', '.join(failed_pages[:5])}"
            elif failed_pages:
                final_status = "completed"
                final_stage = partial_stage
                err_msg = (
                    f"{len(failed_pages)}/{total} page(s) failed while others succeeded: "
                    f"{', '.join(failed_pages[:5])}"
                )
            else:
                final_status = "completed"
                final_stage = finished_stage
                err_msg = None

            res = db.execute(
                update(ProcessingJob)
                .where(ProcessingJob.id == parent_job_id, ProcessingJob.status == "running")
                .values(
                    status=final_status,
                    current_stage=final_stage,
                    progress=100,
                    error_message=err_msg,
                    updated_at=utc_now(),
                )
            )
            db.commit()
            return res.rowcount == 1 and final_status == "completed"

    finally:
        hb_thread.stop()
        hb_thread.join(timeout=1.0)


def process_chapter_detect_job(parent_job_id: str) -> bool:
    return _process_chapter_child_jobs(
        parent_job_id,
        process_single_detect_page_job,
        finished_stage="DETECT_CHAPTER_FINISHED",
        partial_stage="DETECT_CHAPTER_PARTIAL",
    )


def process_single_inpaint_page_job(job_id: str) -> bool:
    """Execute real M3a mask generation + inpainting pipeline for one page job."""
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job or job.status != "running" or not job.page_id:
            return False
        page_id = job.page_id
        parent_job_id = job.parent_job_id
        params = dict(job.params or {})

    hb_thread = JobHeartbeatThread(
        job_id,
        interval=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS,
        parent_job_id=parent_job_id,
    )
    hb_thread.start()

    try:
        def check_cancelled() -> bool:
            if _is_job_cancelled(job_id):
                return True
            if parent_job_id and _is_job_cancelled(parent_job_id):
                return True
            return False

        def on_progress(stage: str, pct: int) -> None:
            _update_running_job_progress(job_id, stage, pct)

        with SessionLocal() as db:
            run_page_inpaint_pipeline(
                db=db,
                page_id=page_id,
                job_id=job_id,
                bubble_ids=params.get("bubble_ids"),
                include_types=tuple(params.get("include_types") or ("speech", "narration")),
                dilate_px=params.get("dilate_px"),
                method=str(params.get("method") or "auto"),
                inpaint_provider_name=params.get("inpaint_provider"),
                force=bool(params.get("force", False)),
                allow_high_risk=bool(params.get("allow_high_risk", False)),
                check_cancelled=check_cancelled,
                progress_callback=on_progress,
            )

        with SessionLocal() as db:
            complete_stmt = (
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="completed",
                    current_stage="INPAINT_FINISHED",
                    progress=100,
                    updated_at=utc_now(),
                )
            )
            res = db.execute(complete_stmt)
            db.commit()
            return res.rowcount == 1

    except JobCancelledException:
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(status="cancelled", current_stage="CANCELLED", updated_at=utc_now())
            )
            db.commit()
        return False

    except Exception as exc:
        logger.error(f"[WORKER] Page inpaint job {job_id} (page={page_id}) failed: {exc}", exc_info=True)
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="failed",
                    current_stage="FAILED",
                    error_message=str(exc),
                    updated_at=utc_now(),
                )
            )
            db.commit()
        return False

    finally:
        hb_thread.stop()
        hb_thread.join(timeout=1.0)


def process_chapter_inpaint_job(parent_job_id: str) -> bool:
    return _process_chapter_child_jobs(
        parent_job_id,
        process_single_inpaint_page_job,
        finished_stage="INPAINT_CHAPTER_FINISHED",
        partial_stage="INPAINT_CHAPTER_PARTIAL",
    )


def process_single_translate_page_job(job_id: str) -> bool:
    """Execute M4 context-aware LLM translation for one page job."""
    from app.providers.registry import get_provider_registry
    from app.schemas.translation import TranslatePageRequest
    from app.services.translation_service import translate_page_sync

    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job or job.status != "running" or not job.page_id:
            return False
        page_id = job.page_id
        parent_job_id = job.parent_job_id
        params = dict(job.params or {})

    hb_thread = JobHeartbeatThread(
        job_id,
        interval=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS,
        parent_job_id=parent_job_id,
    )
    hb_thread.start()

    try:
        if _is_job_cancelled(job_id) or (parent_job_id and _is_job_cancelled(parent_job_id)):
            raise JobCancelledException("Job cancelled before translation start.")

        _update_running_job_progress(job_id, "TRANSLATING", 25)
        registry = get_provider_registry(settings)
        t_req = TranslatePageRequest(
            bubble_ids=params.get("bubble_ids"),
            force=bool(params.get("force", False)),
            overwrite_manual=bool(params.get("overwrite_manual", False)),
            dry_run=False,
            provider=params.get("provider"),
            model_name=params.get("model_name"),
            chapter_notes=params.get("chapter_notes"),
        )
        with SessionLocal() as db:
            translate_page_sync(
                db=db,
                page_id=page_id,
                settings=settings,
                registry=registry,
                req=t_req,
                job_id=job_id,
            )

        if _is_job_cancelled(job_id) or (parent_job_id and _is_job_cancelled(parent_job_id)):
            raise JobCancelledException("Job cancelled after translation.")

        with SessionLocal() as db:
            complete_stmt = (
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="completed",
                    current_stage="TRANSLATION_FINISHED",
                    progress=100,
                    updated_at=utc_now(),
                )
            )
            res = db.execute(complete_stmt)
            db.commit()
            return res.rowcount == 1

    except JobCancelledException:
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(status="cancelled", current_stage="CANCELLED", updated_at=utc_now())
            )
            db.commit()
        return False

    except Exception as exc:
        logger.error(f"[WORKER] Page translation job {job_id} (page={page_id}) failed: {exc}", exc_info=True)
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="failed",
                    current_stage="FAILED",
                    error_message=str(exc),
                    updated_at=utc_now(),
                )
            )
            db.commit()
        return False

    finally:
        hb_thread.stop()
        hb_thread.join(timeout=1.0)


def process_chapter_translate_job(parent_job_id: str) -> bool:
    return _process_chapter_child_jobs(
        parent_job_id,
        process_single_translate_page_job,
        finished_stage="TRANSLATE_CHAPTER_FINISHED",
        partial_stage="TRANSLATE_CHAPTER_PARTIAL",
    )


def process_single_attach_bubbles_job(job_id: str) -> bool:
    """Execute background balloon reattachment (single bubble or whole page) with heartbeat & progress."""
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job or job.status != "running" or not job.page_id:
            return False
        page_id = job.page_id
        parent_job_id = job.parent_job_id
        params = dict(job.params or {})

    hb_thread = JobHeartbeatThread(
        job_id,
        interval=settings.WORKER_HEARTBEAT_INTERVAL_SECONDS,
        parent_job_id=parent_job_id,
    )
    hb_thread.start()

    try:
        from app.services import bubble_service
        from app.storage.file_store import FileStore

        def check_cancelled() -> bool:
            if _is_job_cancelled(job_id):
                return True
            if parent_job_id and _is_job_cancelled(parent_job_id):
                return True
            return False

        def on_progress(stage: str, pct: int) -> None:
            _update_running_job_progress(job_id, stage, pct)

        file_store = FileStore(settings.STORAGE_ROOT)
        target_bubble_id = params.get("bubble_id")
        with SessionLocal() as db:
            if target_bubble_id:
                bubble_service.attach_bubble_to_detected_frame(
                    db,
                    str(target_bubble_id),
                    file_store=file_store,
                    check_cancelled=check_cancelled,
                    progress_callback=on_progress,
                )
            else:
                bubble_service.attach_page_bubbles_to_detected_frames(
                    db,
                    page_id,
                    file_store=file_store,
                    check_cancelled=check_cancelled,
                    progress_callback=on_progress,
                )

        with SessionLocal() as db:
            complete_stmt = (
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="completed",
                    current_stage="ATTACH_FINISHED",
                    progress=100,
                    updated_at=utc_now(),
                )
            )
            res = db.execute(complete_stmt)
            db.commit()
            return res.rowcount == 1

    except RuntimeError as exc:
        if "ATTACH_CANCELLED" in str(exc):
            with SessionLocal() as db:
                db.execute(
                    update(ProcessingJob)
                    .where(
                        ProcessingJob.id == job_id,
                        ProcessingJob.status == "running",
                    )
                    .values(status="cancelled", current_stage="CANCELLED", updated_at=utc_now())
                )
                db.commit()
            return False
        logger.error(f"[WORKER] Attach bubbles job {job_id} (page={page_id}) failed: {exc}", exc_info=True)
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="failed",
                    current_stage="FAILED",
                    error_message=str(exc),
                    updated_at=utc_now(),
                )
            )
            db.commit()
        return False

    except Exception as exc:
        logger.error(f"[WORKER] Attach bubbles job {job_id} (page={page_id}) failed: {exc}", exc_info=True)
        with SessionLocal() as db:
            db.execute(
                update(ProcessingJob)
                .where(
                    ProcessingJob.id == job_id,
                    ProcessingJob.status == "running",
                )
                .values(
                    status="failed",
                    current_stage="FAILED",
                    error_message=str(exc),
                    updated_at=utc_now(),
                )
            )
            db.commit()
        return False

    finally:
        hb_thread.stop()
        hb_thread.join(timeout=1.0)


def process_claimed_job(job_id: str) -> bool:
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return False
        jtype = job.job_type

    if jtype == "demo":
        return process_single_demo_job(job_id)
    if jtype == "detect_page":
        return process_single_detect_page_job(job_id)
    if jtype == "detect_chapter":
        return process_chapter_detect_job(job_id)
    if jtype == "inpaint_page":
        return process_single_inpaint_page_job(job_id)
    if jtype == "inpaint_chapter":
        return process_chapter_inpaint_job(job_id)
    if jtype == "translate_page":
        return process_single_translate_page_job(job_id)
    if jtype == "translate_chapter":
        return process_chapter_translate_job(job_id)
    if jtype == "attach_bubbles":
        return process_single_attach_bubbles_job(job_id)
    logger.error(f"[WORKER] Unknown job_type '{jtype}' for job {job_id}")
    return False


def run_worker_loop(
    poll_interval: float = 1.0,
    once: bool = False,
    worker_name: Optional[str] = None,
) -> None:
    """Continuous polling loop for dedicated worker process."""
    setup_logging(settings.LOG_LEVEL)
    if not worker_name:
        worker_name = f"worker_{socket.gethostname()}_{os.getpid()}"

    logger.info(f"=== Starting Dedicated AI Comic Translator Worker [{worker_name}] ===")
    logger.info("Worker ready for jobs: demo, detect_page, detect_chapter (lazy model loading).")

    last_hb_time = 0.0

    try:
        while True:
            now = time.time()
            if now - last_hb_time >= settings.WORKER_HEARTBEAT_INTERVAL_SECONDS:
                try:
                    with SessionLocal() as db:
                        update_worker_heartbeat(db, worker_name, status="online")
                    last_hb_time = now
                except Exception as hb_err:
                    logger.warning(f"[WORKER] Failed to update worker-level heartbeat: {hb_err}")

            with SessionLocal() as db:
                claimed_id = claim_next_pending_job(db, job_types=SUPPORTED_TOP_LEVEL_JOB_TYPES)

            if claimed_id:
                process_claimed_job(claimed_id)
            else:
                if once:
                    break
                time.sleep(poll_interval)
    except KeyboardInterrupt:
        logger.info(f"Worker {worker_name} stopping cleanly on user interrupt.")
        try:
            with SessionLocal() as db:
                update_worker_heartbeat(db, worker_name, status="offline")
        except Exception:
            pass


if __name__ == "__main__":
    once_flag = "--once" in sys.argv
    run_worker_loop(once=once_flag)
