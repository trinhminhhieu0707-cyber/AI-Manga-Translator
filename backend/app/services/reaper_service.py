from datetime import timedelta
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.base import utc_now
from app.models.job import ProcessingJob
from app.models.worker import WorkerHeartbeat

logger = get_logger("services.reaper")


def reap_stale_jobs(db: Session, timeout_seconds: int = 60) -> int:
    """
    Reaper: Finds running jobs that haven't sent a heartbeat/update within timeout_seconds.
    Marks them as failed with error 'Worker process died or timed out'.
    Guarantees that abandoned jobs never stay stuck in 'running' forever.
    """
    cutoff = utc_now() - timedelta(seconds=timeout_seconds)

    # Find candidate running jobs
    stmt = (
        select(ProcessingJob.id)
        .where(
            ProcessingJob.status == "running",
            ProcessingJob.updated_at < cutoff,
        )
    )
    stale_ids = list(db.scalars(stmt).all())
    if not stale_ids:
        return 0

    # Mark as failed conditionally
    update_stmt = (
        update(ProcessingJob)
        .where(
            ProcessingJob.id.in_(stale_ids),
            ProcessingJob.status == "running",
        )
        .values(
            status="failed",
            error_message="Worker process died or timed out",
            current_stage="FAILED_TIMEOUT",
            updated_at=utc_now(),
        )
    )
    res = db.execute(update_stmt)
    db.commit()

    reaped_count = res.rowcount
    if reaped_count > 0:
        logger.warning(
            f"[REAPER] Reaped {reaped_count} abandoned running job(s) timed out after {timeout_seconds}s: {stale_ids}"
        )
    return reaped_count


def update_worker_heartbeat(db: Session, worker_name: str, status: str = "online") -> None:
    """Record worker alive signal."""
    now = utc_now()
    stmt = select(WorkerHeartbeat).where(WorkerHeartbeat.worker_name == worker_name)
    hb = db.scalar(stmt)
    if hb:
        hb.last_heartbeat = now
        hb.status = status
    else:
        hb = WorkerHeartbeat(worker_name=worker_name, last_heartbeat=now, status=status)
        db.add(hb)
    db.commit()


def check_worker_status(db: Session, threshold_seconds: int = 15) -> tuple[bool, int]:
    """Check if at least one worker process is active and running."""
    cutoff = utc_now() - timedelta(seconds=threshold_seconds)
    stmt = select(WorkerHeartbeat).where(
        WorkerHeartbeat.status == "online",
        WorkerHeartbeat.last_heartbeat >= cutoff,
    )
    active = list(db.scalars(stmt).all())
    return (len(active) > 0, len(active))

