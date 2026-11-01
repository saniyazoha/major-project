from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health", status_code=status.HTTP_200_OK)
@router.get("/health/liveness", status_code=status.HTTP_200_OK)
def health_check():
    """Liveness probe confirming that the application process and event loop are running.

    This endpoint performs no I/O, does not touch the database, and does not load AI models.
    Recommended for container orchestration liveness checks.
    """
    return {"status": "ok"}


@router.get("/health/db", status_code=status.HTTP_200_OK)
@router.get("/health/readiness", status_code=status.HTTP_200_OK)
@router.get("/health/ready", status_code=status.HTTP_200_OK)
def db_health_check(db: Session = Depends(get_db)):
    """Readiness probe checking database connectivity.

    Executes a bounded SELECT 1 query against the configured database.
    Recommended for deployment readiness probes before traffic is routed to the instance.
    """
    try:
        db.execute(text("SELECT 1"), execution_options={"timeout": 5})
        return {"status": "ok", "database": "connected"}
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed"
        )
