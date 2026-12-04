import asyncio
from contextlib import asynccontextmanager
from typing import Optional, Dict, Any
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings
import app.core.database as core_db
from app.core.logging import setup_logging, get_logger
from app.core.exceptions import (
    AppException,
    app_exception_handler,
    http_exception_handler,
    validation_exception_handler,
    generic_exception_handler,
)
from app.api.router import api_router
from app.models.job import ProcessingJob
from app.services.job_service import _compute_sub_jobs_summary
from app.services.reaper_service import reap_stale_jobs

settings = get_settings()
logger = get_logger("app.main")


async def reaper_background_loop():
    """Periodic task running inside FastAPI process to reap abandoned jobs."""
    logger.info(f"Reaper service started (timeout={settings.WORKER_TIMEOUT_SECONDS}s, interval={settings.REAPER_INTERVAL_SECONDS}s)")
    try:
        while True:
            try:
                with core_db.SessionLocal() as db:
                    reap_stale_jobs(db, timeout_seconds=settings.WORKER_TIMEOUT_SECONDS)
            except Exception as e:
                logger.error(f"[REAPER ERROR] Stale job reaper encountered an error: {e}", exc_info=True)
            await asyncio.sleep(settings.REAPER_INTERVAL_SECONDS)
    except asyncio.CancelledError:
        logger.info("Reaper service stopped.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    setup_logging(settings.LOG_LEVEL)
    settings.STORAGE_ROOT.mkdir(parents=True, exist_ok=True)
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION} [{settings.ENV}]")
    logger.info(f"Storage root initialized at: {settings.STORAGE_ROOT.resolve()}")

    # Run reaper once immediately at startup, then keep running in background
    reaper_task = asyncio.create_task(reaper_background_loop())
    yield
    # Shutdown
    reaper_task.cancel()
    logger.info(f"Shutting down {settings.PROJECT_NAME}")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="One-click AI Comic Translator Backend (Spec v3 Architecture)",
    lifespan=lifespan,
)

# CORS Middleware (only configured localhost origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Centralized Exception Handlers
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# Mount API Routers under /api/v1
app.include_router(api_router, prefix="/api/v1")


def _get_job_snapshot_sync(job_id: str) -> Optional[Dict[str, Any]]:
    """Short, atomic read query from SQLite. Never holds session open."""
    with core_db.SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        if not job:
            return None
        is_sim = job.job_type == "demo"
        sub_summary = (
            _compute_sub_jobs_summary(db, job.id)
            if job.job_type == "detect_chapter"
            else None
        )
        return {
            "job_id": job.id,
            "chapter_id": job.chapter_id,
            "page_id": job.page_id,
            "job_type": job.job_type,
            "status": job.status,
            "current_stage": job.current_stage,
            "progress": job.progress,
            "error_message": job.error_message,
            "updated_at": job.updated_at.isoformat() if job.updated_at else None,
            "is_simulation": is_sim,
            "notice": "[SIMULATED / DEMO - NOT AI]" if is_sim else "[AI PIPELINE]",
            "sub_jobs_summary": sub_summary,
        }


# WebSocket Endpoint for live job updates (Pure DB-polling, strictly read-only)
@app.websocket("/ws/jobs/{job_id}")
async def websocket_job_progress(websocket: WebSocket, job_id: str):
    await websocket.accept()
    last_sent_signature = None

    try:
        while True:
            # Query DB snapshot non-blocking in threadpool
            job_data = await run_in_threadpool(_get_job_snapshot_sync, job_id)

            if not job_data:
                await websocket.send_json({
                    "job_id": job_id,
                    "status": "failed",
                    "error_message": f"Job '{job_id}' not found.",
                })
                break

            current_signature = (
                job_data["status"],
                job_data["progress"],
                job_data["current_stage"],
                job_data["updated_at"],
                str(job_data.get("sub_jobs_summary")),
            )

            # Send update only when state changes
            if current_signature != last_sent_signature:
                await websocket.send_json(job_data)
                last_sent_signature = current_signature

            # Stop and close cleanly when job reaches terminal status
            if job_data["status"] in ("completed", "failed", "cancelled"):
                break

            await asyncio.sleep(settings.WS_POLL_INTERVAL_SECONDS)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.warning(f"WebSocket connection error on job {job_id}: {e}", exc_info=True)
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=(settings.ENV == "development"),
    )
