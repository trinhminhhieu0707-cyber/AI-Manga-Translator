import sys
import subprocess
import threading
import time
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.job import ProcessingJob
from app.pipeline.worker import (
    claim_next_pending_job,
    process_single_demo_job,
    JobHeartbeatThread,
)
from app.services.reaper_service import (
    reap_stale_jobs,
    update_worker_heartbeat,
)


def test_trigger_and_get_demo_job(client: TestClient):
    """API creates job in PENDING state in SQLite queue without executing in BackgroundTasks."""
    p = client.post("/api/v1/projects", json={"title": "Job Test Comic"}).json()
    c = client.post(
        f"/api/v1/projects/{p['id']}/chapters",
        json={"title": "Job Chapter", "chapter_number": 1},
    ).json()

    res = client.post(
        f"/api/v1/chapters/{c['id']}/jobs/demo",
        json={"delay_per_stage_seconds": 0.01},
    )
    assert res.status_code == 202
    job_data = res.json()
    assert job_data["job_type"] == "demo"
    assert job_data["status"] == "pending"
    assert job_data["is_simulation"] is True

    job_id = job_data["id"]
    get_res = client.get(f"/api/v1/jobs/{job_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == job_id
    assert get_res.json()["status"] == "pending"


def test_atomic_job_claim_prevents_duplicate_processing(db_session: Session):
    """Requirement 4: Two workers racing to claim the same pending job. Exactly 1 must win."""
    job = ProcessingJob(
        job_type="demo",
        status="pending",
        progress=0,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    results = []
    barrier = threading.Barrier(2)

    def worker_claim():
        barrier.wait()
        from app.core.database import SessionLocal
        with SessionLocal() as thread_session:
            claimed = claim_next_pending_job(thread_session, job_type="demo")
            results.append(claimed)

    t1 = threading.Thread(target=worker_claim)
    t2 = threading.Thread(target=worker_claim)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Exactly one worker claimed the job, the other got None
    assert results.count(job.id) == 1
    assert results.count(None) == 1

    db_session.refresh(job)
    assert job.status == "running"


def test_demo_worker_execution_lifecycle(db_session: Session):
    """Worker claims job from pending, processes stages, and finishes in completed status."""
    job = ProcessingJob(
        job_type="demo",
        status="pending",
        progress=0,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    # Worker claims job atomically
    claimed_id = claim_next_pending_job(db_session, job_type="demo")
    assert claimed_id == job.id

    # Execute stages
    completed = process_single_demo_job(job.id, stage_delay_seconds=0.01)
    assert completed is True

    db_session.refresh(job)
    assert job.status == "completed"
    assert job.progress == 100
    assert job.current_stage == "DEMO_SIMULATED_FINISHED"


def test_job_heartbeat_thread_updates_job_timestamp(db_session: Session):
    """Requirement 1: Worker heartbeat thread pulses updated_at during stage execution."""
    job = ProcessingJob(
        job_type="demo",
        status="running",
        progress=25,
        current_stage="DEMO_STAGE_1",
        updated_at=utc_now() - timedelta(seconds=10),
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    old_time = job.updated_at

    hb = JobHeartbeatThread(job.id, interval=0.05)
    hb.start()
    time.sleep(0.15)
    hb.stop()
    hb.join(timeout=1.0)

    db_session.refresh(job)
    assert job.updated_at > old_time


def test_reaper_handles_abandoned_dead_worker_job(db_session: Session):
    """Requirement 2: Running job whose heartbeat timed out (>60s) is marked as failed by reaper."""
    stale_time = utc_now() - timedelta(seconds=120)
    job = ProcessingJob(
        job_type="demo",
        status="running",
        progress=50,
        current_stage="DEMO_STAGE_2",
        updated_at=stale_time,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    # Run reaper with 60s timeout
    reaped = reap_stale_jobs(db_session, timeout_seconds=60)
    assert reaped >= 1

    db_session.refresh(job)
    assert job.status == "failed"
    assert job.error_message == "Worker process died or timed out"
    assert job.current_stage == "FAILED_TIMEOUT"


def test_cancel_mid_flight_prevents_completed_overwrite(client: TestClient, db_session: Session):
    """Requirement 5: Cancelled job is aborted and never overwritten to completed."""
    job = ProcessingJob(
        job_type="demo",
        status="running",
        progress=25,
        current_stage="DEMO_STAGE_1",
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    # Cancel via API
    cancel_res = client.post(f"/api/v1/jobs/{job.id}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    # Worker attempts to process
    executed = process_single_demo_job(job.id, stage_delay_seconds=0.01)
    assert executed is False

    db_session.refresh(job)
    assert job.status == "cancelled"


def test_websocket_polls_db_and_emits_all_stages(client: TestClient, db_session: Session):
    """Requirement 4 & 7: WebSocket reads DB snapshots and pushes updates to client."""
    job = ProcessingJob(
        job_type="demo",
        status="running",
        progress=10,
        current_stage="STAGE_1",
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    with client.websocket_connect(f"/ws/jobs/{job.id}") as websocket:
        # Initial snapshot from DB
        msg1 = websocket.receive_json()
        assert msg1["job_id"] == job.id
        assert msg1["progress"] == 10
        assert msg1["status"] == "running"

        # Update in DB (simulating worker process writing to SQLite)
        job.progress = 50
        job.current_stage = "STAGE_2"
        job.updated_at = utc_now()
        db_session.commit()

        msg2 = websocket.receive_json()
        assert msg2["progress"] == 50
        assert msg2["current_stage"] == "STAGE_2"

        # Complete in DB
        job.progress = 100
        job.status = "completed"
        job.current_stage = "FINISHED"
        job.updated_at = utc_now()
        db_session.commit()

        msg3 = websocket.receive_json()
        assert msg3["status"] == "completed"
        assert msg3["progress"] == 100


def test_healthcheck_reports_worker_online_status(client: TestClient, db_session: Session):
    """Requirement 3: /health endpoint reports worker_online status based on heartbeats."""
    # Initially no worker heartbeat
    res1 = client.get("/api/v1/health")
    assert res1.status_code == 200
    assert "worker_online" in res1.json()

    # Worker pulses heartbeat
    update_worker_heartbeat(db_session, worker_name="test_worker_1", status="online")

    res2 = client.get("/api/v1/health")
    assert res2.status_code == 200
    assert res2.json()["worker_online"] is True
    assert res2.json()["active_workers"] >= 1
