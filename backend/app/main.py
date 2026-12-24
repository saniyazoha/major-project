import logging
from typing import Optional
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.routes import health, auth, subjects, batches, lectures, students, doubts, faculty, flashcards
from app.db.session import SessionLocal
from app.services.job_service import recover_stale_jobs, PeriodicStaleJobSweeper

logger = logging.getLogger(__name__)

docs_url = "/docs" if settings.DOCS_ENABLED else None
redoc_url = "/redoc" if settings.DOCS_ENABLED else None
openapi_url = "/openapi.json" if settings.DOCS_ENABLED else None

app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    docs_url=docs_url,
    redoc_url=redoc_url,
    openapi_url=openapi_url,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(subjects.router)
app.include_router(batches.router)
app.include_router(lectures.router)
app.include_router(students.router)
app.include_router(doubts.router)
app.include_router(faculty.router)
app.include_router(flashcards.router)


_periodic_sweeper: Optional[PeriodicStaleJobSweeper] = None


@app.on_event("startup")
def startup_stale_job_recovery():
    """Recover abandoned or interrupted processing jobs on server startup and start periodic sweeper."""
    global _periodic_sweeper
    try:
        db = SessionLocal()
        try:
            recovery_result = recover_stale_jobs(db)
            if recovery_result.get("recovered_transcriptions") or recovery_result.get("recovered_generations"):
                logger.info(
                    f"Startup stale job recovery executed: "
                    f"recovered {len(recovery_result['recovered_transcriptions'])} transcriptions, "
                    f"{len(recovery_result['recovered_generations'])} generations."
                )
        finally:
            db.close()
    except Exception as e:
        logger.warning(f"Startup stale job recovery encountered an error (continuing startup): {e}")

    try:
        _periodic_sweeper = PeriodicStaleJobSweeper(
            session_factory=SessionLocal,
            interval_seconds=60.0,
        )
        _periodic_sweeper.start()
    except Exception as e:
        logger.warning(f"Failed to start periodic stale job sweeper: {e}")


@app.on_event("shutdown")
def shutdown_stale_job_sweeper():
    """Stop periodic sweeper cleanly on shutdown."""
    global _periodic_sweeper
    if _periodic_sweeper is not None:
        try:
            _periodic_sweeper.stop(timeout=5.0)
        except Exception as e:
            logger.warning(f"Error stopping periodic sweeper: {e}")
        finally:
            _periodic_sweeper = None


@app.get("/")
def root():
    return {"message": "Welcome to SABHA API"}
