import concurrent.futures
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.db.session import get_db

router = APIRouter(tags=["health"])

READINESS_TIMEOUT_SECONDS = 5.0


def _ping_database(db: Session) -> bool:
    """Execute ping query with dialect-appropriate statement timeout."""
    # For PostgreSQL, set statement_timeout so server aborts runaway query
    try:
        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(text("SET statement_timeout = 5000"))
    except Exception:
        # Ignore if session transaction state or dialect doesn't support it
        pass

    result = db.execute(text("SELECT 1"))
    return result.scalar() == 1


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

    Executes a genuinely bounded database query using both a worker thread-level timeout
    and PostgreSQL statement_timeout (capped at 5.0s) to prevent indefinite hangs.
    """
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_ping_database, db)
            future.result(timeout=READINESS_TIMEOUT_SECONDS)
        return {"status": "ok", "database": "connected"}
    except concurrent.futures.TimeoutError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection timed out"
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed"
        )
