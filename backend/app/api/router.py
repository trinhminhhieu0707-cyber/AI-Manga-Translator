from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.database import get_db
from app.schemas.common import HealthResponse
from app.services.reaper_service import check_worker_status
from app.api.v1 import projects, chapters, pages, jobs, bubbles, providers, translation

settings = get_settings()

api_router = APIRouter()

# Healthcheck endpoint
@api_router.get("/health", response_model=HealthResponse, tags=["health"])
def healthcheck(db: Session = Depends(get_db)):
    db_status = "healthy"
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"

    storage_status = "healthy" if settings.STORAGE_ROOT.exists() else "created"
    settings.STORAGE_ROOT.mkdir(parents=True, exist_ok=True)

    worker_online, active_workers = check_worker_status(db, threshold_seconds=15)

    return HealthResponse(
        status="ok" if db_status == "healthy" else "degraded",
        version=settings.VERSION,
        database=db_status,
        storage=storage_status,
        worker_online=worker_online,
        active_workers=active_workers,
    )

# Include v1 modules
api_router.include_router(projects.router)
api_router.include_router(chapters.router)
api_router.include_router(pages.router)
api_router.include_router(jobs.router)
api_router.include_router(bubbles.router)
api_router.include_router(providers.router)
api_router.include_router(translation.router)

