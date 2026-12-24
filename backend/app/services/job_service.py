"""Job Safety and Concurrency Service for Lect-AI One-Lecturer Pilot.

Provides:
- In-process concurrency control for transcription and generation jobs.
- Single-job execution for transcription (at most 1 active).
- Single-job execution for generation (at most 1 active).
- Simultaneous transcription and generation concurrency (1 of each permitted concurrently).
- Duplicate job prevention and queue/busy state reporting.
- Confident stale-job recovery for interrupted/abandoned processing jobs.

NOTE: In-process locks apply to the single-instance backend process.
They do not coordinate across multiple distributed workers or server instances.
"""

import logging
import threading
from datetime import datetime, timezone
from typing import Dict, Optional, Set, Tuple, Any, List
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.lecture import Lecture
from app.models.transcript import Transcript

logger = logging.getLogger(__name__)

# Default timeout beyond which an abandoned processing job is considered stale (5 minutes / 300 seconds)
DEFAULT_STALE_TIMEOUT_SECONDS: int = 300


class JobCoordinator:
    """Thread-safe in-process concurrency manager with strict FIFO queueing for jobs.

    Guarantees for the single-instance deployment:
    - At most 1 transcription job runs at a time.
    - At most 1 generation job runs at a time.
    - 1 transcription and 1 generation CAN run simultaneously without blocking each other.
    - Strict FIFO order is preserved for queued jobs using condition variables.
    - Duplicate submissions for the same lecture are detected and rejected (HTTP 409).
    - Clear 'queued' status is reported when a job must wait behind an active job.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._transcription_cond = threading.Condition(self._lock)
        self._generation_cond = threading.Condition(self._lock)

        # Active job IDs
        self._active_transcription_id: Optional[int] = None
        self._active_generation_id: Optional[int] = None

        # FIFO queues for ordered execution
        self._transcription_fifo: List[int] = []
        self._generation_fifo: List[int] = []

        # Fast membership tracking
        self._active_transcriptions: Set[int] = set()
        self._queued_transcriptions: Set[int] = set()

        self._active_generations: Set[int] = set()
        self._queued_generations: Set[int] = set()

    # =========================================================================
    # Transcription Management
    # =========================================================================

    def register_transcription(self, lecture_id: int) -> Tuple[str, Optional[str]]:
        """Register a transcription submission before initiating background work.

        Returns:
            ("processing", None) - Job can start immediately as the active transcription.
            ("queued", None) - Another transcription is currently running; this job is queued in FIFO order.
            ("rejected", reason) - Job for this lecture is already active or queued.
        """
        with self._lock:
            if lecture_id in self._active_transcriptions or lecture_id in self._queued_transcriptions:
                return "rejected", "A transcription job for this lecture is already in progress or queued."

            if self._active_transcription_id is not None or len(self._transcription_fifo) > 0:
                self._queued_transcriptions.add(lecture_id)
                self._transcription_fifo.append(lecture_id)
                return "queued", None

            self._active_transcription_id = lecture_id
            self._active_transcriptions.add(lecture_id)
            return "processing", None

    def acquire_transcription_gate(self, lecture_id: int):
        """Context manager to gate transcription execution with strict FIFO order."""
        return _JobGate(
            coordinator=self,
            job_type="transcription",
            lecture_id=lecture_id,
        )

    # =========================================================================
    # Generation Management
    # =========================================================================

    def register_generation(self, lecture_id: int) -> Tuple[str, Optional[str]]:
        """Register a generation submission before initiating background work.

        Returns:
            ("processing", None) - Job can start immediately as the active generation.
            ("queued", None) - Another generation is currently running; this job is queued in FIFO order.
            ("rejected", reason) - Job for this lecture is already active or queued.
        """
        with self._lock:
            if lecture_id in self._active_generations or lecture_id in self._queued_generations:
                return "rejected", "A content generation job for this lecture is already in progress or queued."

            if self._active_generation_id is not None or len(self._generation_fifo) > 0:
                self._queued_generations.add(lecture_id)
                self._generation_fifo.append(lecture_id)
                return "queued", None

            self._active_generation_id = lecture_id
            self._active_generations.add(lecture_id)
            return "processing", None

    def acquire_generation_gate(self, lecture_id: int):
        """Context manager to gate generation execution with strict FIFO order."""
        return _JobGate(
            coordinator=self,
            job_type="generation",
            lecture_id=lecture_id,
        )

    # =========================================================================
    # State Inspection & Cleanup
    # =========================================================================

    def is_transcription_active(self, lecture_id: int) -> bool:
        """Check if lecture is currently actively transcribing or queued for transcription."""
        with self._lock:
            return lecture_id in self._active_transcriptions or lecture_id in self._queued_transcriptions

    def is_generation_active(self, lecture_id: int) -> bool:
        """Check if lecture is currently actively generating or queued for generation."""
        with self._lock:
            return lecture_id in self._active_generations or lecture_id in self._queued_generations

    def unregister_transcription(self, lecture_id: int) -> None:
        """Remove lecture from transcription tracking (e.g. if scheduling fails)."""
        with self._lock:
            if self._active_transcription_id == lecture_id:
                self._active_transcription_id = None
            self._active_transcriptions.discard(lecture_id)
            self._queued_transcriptions.discard(lecture_id)
            if lecture_id in self._transcription_fifo:
                self._transcription_fifo.remove(lecture_id)
            self._transcription_cond.notify_all()

    def unregister_generation(self, lecture_id: int) -> None:
        """Remove lecture from generation tracking (e.g. if scheduling fails)."""
        with self._lock:
            if self._active_generation_id == lecture_id:
                self._active_generation_id = None
            self._active_generations.discard(lecture_id)
            self._queued_generations.discard(lecture_id)
            if lecture_id in self._generation_fifo:
                self._generation_fifo.remove(lecture_id)
            self._generation_cond.notify_all()

    def get_status(self) -> Dict[str, Any]:
        """Return snapshot of currently active and queued jobs."""
        with self._lock:
            return {
                "active_transcriptions": list(self._active_transcriptions),
                "queued_transcriptions": list(self._transcription_fifo),
                "active_generations": list(self._active_generations),
                "queued_generations": list(self._generation_fifo),
            }

    def reset(self) -> None:
        """Reset in-memory job coordination state. For test isolation and recovery."""
        with self._lock:
            self._active_transcription_id = None
            self._active_generation_id = None
            self._transcription_fifo.clear()
            self._generation_fifo.clear()
            self._active_transcriptions.clear()
            self._queued_transcriptions.clear()
            self._active_generations.clear()
            self._queued_generations.clear()
            self._transcription_cond.notify_all()
            self._generation_cond.notify_all()


class _JobGate:
    """Internal context manager guaranteeing strict FIFO acquisition and atomic release."""

    def __init__(self, coordinator: JobCoordinator, job_type: str, lecture_id: int):
        self.coordinator = coordinator
        self.job_type = job_type
        self.lecture_id = lecture_id

    def __enter__(self):
        with self.coordinator._lock:
            if self.job_type == "transcription":
                if self.coordinator._active_transcription_id != self.lecture_id:
                    if self.lecture_id not in self.coordinator._transcription_fifo:
                        self.coordinator._transcription_fifo.append(self.lecture_id)
                    try:
                        while self.coordinator._active_transcription_id is not None or (
                            self.coordinator._transcription_fifo and self.coordinator._transcription_fifo[0] != self.lecture_id
                        ):
                            self.coordinator._transcription_cond.wait()
                    except Exception:
                        if self.lecture_id in self.coordinator._transcription_fifo:
                            self.coordinator._transcription_fifo.remove(self.lecture_id)
                        self.coordinator._queued_transcriptions.discard(self.lecture_id)
                        self.coordinator._transcription_cond.notify_all()
                        raise
                    if self.coordinator._transcription_fifo and self.coordinator._transcription_fifo[0] == self.lecture_id:
                        self.coordinator._transcription_fifo.pop(0)
                    self.coordinator._active_transcription_id = self.lecture_id
                    self.coordinator._queued_transcriptions.discard(self.lecture_id)
                    self.coordinator._active_transcriptions.add(self.lecture_id)
            else:
                if self.coordinator._active_generation_id != self.lecture_id:
                    if self.lecture_id not in self.coordinator._generation_fifo:
                        self.coordinator._generation_fifo.append(self.lecture_id)
                    try:
                        while self.coordinator._active_generation_id is not None or (
                            self.coordinator._generation_fifo and self.coordinator._generation_fifo[0] != self.lecture_id
                        ):
                            self.coordinator._generation_cond.wait()
                    except Exception:
                        if self.lecture_id in self.coordinator._generation_fifo:
                            self.coordinator._generation_fifo.remove(self.lecture_id)
                        self.coordinator._queued_generations.discard(self.lecture_id)
                        self.coordinator._generation_cond.notify_all()
                        raise
                    if self.coordinator._generation_fifo and self.coordinator._generation_fifo[0] == self.lecture_id:
                        self.coordinator._generation_fifo.pop(0)
                    self.coordinator._active_generation_id = self.lecture_id
                    self.coordinator._queued_generations.discard(self.lecture_id)
                    self.coordinator._active_generations.add(self.lecture_id)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        with self.coordinator._lock:
            if self.job_type == "transcription":
                if self.coordinator._active_transcription_id == self.lecture_id:
                    self.coordinator._active_transcription_id = None
                self.coordinator._active_transcriptions.discard(self.lecture_id)
                self.coordinator._queued_transcriptions.discard(self.lecture_id)
                if self.lecture_id in self.coordinator._transcription_fifo:
                    self.coordinator._transcription_fifo.remove(self.lecture_id)
                self.coordinator._transcription_cond.notify_all()
            else:
                if self.coordinator._active_generation_id == self.lecture_id:
                    self.coordinator._active_generation_id = None
                self.coordinator._active_generations.discard(self.lecture_id)
                self.coordinator._queued_generations.discard(self.lecture_id)
                if self.lecture_id in self.coordinator._generation_fifo:
                    self.coordinator._generation_fifo.remove(self.lecture_id)
                self.coordinator._generation_cond.notify_all()


# Default singleton instance for the single-instance backend process
default_job_coordinator = JobCoordinator()


# =============================================================================
# Stale Job Recovery
# =============================================================================

def recover_stale_jobs(
    db: Session,
    threshold_seconds: Optional[int] = None,
    now_utc: Optional[datetime] = None,
    coordinator: Optional[JobCoordinator] = None,
) -> Dict[str, Any]:
    """Recover genuinely stale processing jobs on server startup or maintenance.

    Requirements & Safeguards:
    - Never touch jobs marked 'completed', 'failed', 'draft', or 'broadcast'.
    - Never touch jobs actively running or queued in the coordinator on this instance.
    - Only recover jobs whose last recorded update is older than threshold_seconds (default 5 mins / 300 seconds).
    - Preserves helpful, user-visible recovery messages for faculty retry.
    """
    timeout = (
        threshold_seconds
        if threshold_seconds is not None
        else getattr(settings, "STALE_JOB_TIMEOUT_SECONDS", DEFAULT_STALE_TIMEOUT_SECONDS)
    )
    now = now_utc if now_utc is not None else datetime.now(timezone.utc)
    coord = coordinator or default_job_coordinator

    recovered_transcriptions: List[int] = []
    unmodified_transcriptions: List[int] = []
    recovered_generations: List[int] = []
    unmodified_generations: List[int] = []

    # 1. Stale Transcriptions
    processing_transcripts = db.query(Transcript).filter(Transcript.status == "processing").all()
    for t in processing_transcripts:
        # If currently active in memory on this instance, leave untouched
        if coord.is_transcription_active(t.lecture_id):
            unmodified_transcriptions.append(t.lecture_id)
            continue

        ref_time = t.updated_at if t.updated_at else t.created_at
        if ref_time:
            ref_utc = ref_time if ref_time.tzinfo else ref_time.replace(tzinfo=timezone.utc)
            elapsed = (now - ref_utc).total_seconds()
        else:
            elapsed = float("inf")

        if elapsed > timeout:
            t.status = "failed"
            t.error_message = (
                "Transcription job timed out or was interrupted by a server restart. "
                "You can safely retry transcription."
            )
            recovered_transcriptions.append(t.lecture_id)
        else:
            unmodified_transcriptions.append(t.lecture_id)

    # 2. Stale Generations
    processing_lectures = db.query(Lecture).filter(Lecture.status == "processing_generation").all()
    for lec in processing_lectures:
        # If currently active in memory on this instance, leave untouched
        if coord.is_generation_active(lec.id):
            unmodified_generations.append(lec.id)
            continue

        ref_time = (
            lec.transcript.updated_at
            if lec.transcript and lec.transcript.updated_at
            else lec.created_at
        )
        if ref_time:
            ref_utc = ref_time if ref_time.tzinfo else ref_time.replace(tzinfo=timezone.utc)
            elapsed = (now - ref_utc).total_seconds()
        else:
            elapsed = float("inf")

        if elapsed > timeout:
            lec.status = "generation_failed"
            lec.generation_error_message = (
                "Content generation job timed out or was interrupted by a server restart. "
                "You can safely retry generation."
            )
            recovered_generations.append(lec.id)
        else:
            unmodified_generations.append(lec.id)

    if recovered_transcriptions or recovered_generations:
        db.commit()

    return {
        "recovered_transcriptions": recovered_transcriptions,
        "unmodified_transcriptions": unmodified_transcriptions,
        "recovered_generations": recovered_generations,
        "unmodified_generations": unmodified_generations,
        "threshold_seconds": timeout,
    }


class PeriodicStaleJobSweeper:
    """Background periodic sweeper that safely detects and recovers interrupted stale jobs.

    Guarantees:
    - Runs in a background daemon thread at a configurable interval (default 60 seconds).
    - Checks database for jobs in 'processing' or 'processing_generation' older than threshold.
    - Always respects the coordinator: actively running jobs on this instance are never touched.
    - Handles exceptions gracefully and closes sessions cleanly to prevent leaks.
    """

    def __init__(
        self,
        session_factory,
        interval_seconds: float = 60.0,
        coordinator: Optional[JobCoordinator] = None,
        threshold_seconds: Optional[int] = None,
    ):
        self.session_factory = session_factory
        self.interval_seconds = interval_seconds
        self.coordinator = coordinator or default_job_coordinator
        self.threshold_seconds = threshold_seconds
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start the background sweep thread if not already running."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="PeriodicStaleJobSweeper",
            daemon=True,
        )
        self._thread.start()
        logger.info(f"PeriodicStaleJobSweeper started with interval={self.interval_seconds}s")

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the sweeper thread to stop and wait for it to join."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        logger.info("PeriodicStaleJobSweeper stopped")

    def is_running(self) -> bool:
        """Return True if background sweeper thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    def sweep_once(self, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
        """Perform a single recovery sweep using a fresh database session."""
        db: Session = self.session_factory()
        try:
            result = recover_stale_jobs(
                db=db,
                threshold_seconds=self.threshold_seconds,
                now_utc=now_utc,
                coordinator=self.coordinator,
            )
            rec_t = len(result.get("recovered_transcriptions", []))
            rec_g = len(result.get("recovered_generations", []))
            if rec_t or rec_g:
                logger.info(
                    f"Periodic stale job sweep recovered {rec_t} transcriptions, {rec_g} generations."
                )
            return result
        except Exception as e:
            logger.warning(f"Periodic stale job sweep encountered an error: {e}")
            return {
                "recovered_transcriptions": [],
                "unmodified_transcriptions": [],
                "recovered_generations": [],
                "unmodified_generations": [],
                "error": str(e),
            }
        finally:
            db.close()

    def _run_loop(self) -> None:
        """Thread loop running sweeps until stop_event is set."""
        while not self._stop_event.is_set():
            if self._stop_event.wait(self.interval_seconds):
                break
            self.sweep_once()
