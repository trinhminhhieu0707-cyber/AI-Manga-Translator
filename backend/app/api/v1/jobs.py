from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.job import JobResponse, JobCancelResponse
from app.services import job_service

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{id}", response_model=JobResponse)
def get_job(id: str, db: Session = Depends(get_db)):
    job = job_service.get_job(db, id)
    return job_service._to_job_response(job, db=db)


@router.post("/{id}/cancel", response_model=JobCancelResponse)
def cancel_job(id: str, db: Session = Depends(get_db)):
    job = job_service.cancel_job(db, id)
    is_sim = job.job_type == "demo"
    return JobCancelResponse(
        id=job.id,
        status=job.status,
        message=(
            "Demo job cancelled successfully. [SIMULATED / DEMO - NOT AI]"
            if is_sim
            else "Job cancelled successfully."
        ),
    )

