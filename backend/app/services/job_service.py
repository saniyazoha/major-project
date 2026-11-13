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

# Default timeout beyond which an abandoned processing job is considered stale (15 minutes / 900 seconds)
DEFAULT_STALE_TIMEOUT_SECONDS: int = 900


class JobCoordinator:
    """Thread-safe in-process concurrency manager for transcription and generation jobs.

    Guarantees for the single-instance deployment:
    - At most 1 transcription job runs at a time.
    - At most 1 generation job runs at a time.
    - 1 transcription and 1 generation CAN run simultaneously.
    - Duplicate submissions for the same lecture are detected and rejected (HTTP 409).
    - Clear 'queued' status is reported when a job must wait behind an active job.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._transcription_lock = threading.Lock()
        self._generation_lock = threading.Lock()

        # Track active and queued lecture IDs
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
            ("queued", None) - Another transcription is currently running; this job is queued.
            ("rejected", reason) - Job for this lecture is already active or queued.
        """
        with self._lock:
            if lecture_id in self._active_transcriptions or lecture_id in self._queued_transcriptions:
                return "rejected", "A transcription job for this lecture is already in progress or queued."

            if len(self._active_transcriptions) > 0:
                self._queued_transcriptions.add(lecture_id)
                return "queued", None

            self._active_transcriptions.add(lecture_id)
            return "processing", None

    def acquire_transcription_gate(self, lecture_id: int):
        """Context manager to gate transcription execution.
        Blocks until the transcription lock is acquired, guaranteeing at most 1 transcription runs at a time.
        """
        return _JobGate(
            coordinator=self,
            job_type="transcription",
            lecture_id=lecture_id,
            lock=self._transcription_lock,
        )

    # =========================================================================
    # Generation Management
    # =========================================================================

    def register_generation(self, lecture_id: int) -> Tuple[str, Optional[str]]:
        """Register a generation submission before initiating background work.

        Returns:
            ("processing", None) - Job can start immediately as the active generation.
            ("queued", None) - Another generation is currently running; this job is queued.
            ("rejected", reason) - Job for this lecture is already active or queued.
        """
        with self._lock:
            if lecture_id in self._active_generations or lecture_id in self._queued_generations:
                return "rejected", "A content generation job for this lecture is already in progress or queued."

            if len(self._active_generations) > 0:
                self._queued_generations.add(lecture_id)
                return "queued", None

            self._active_generations.add(lecture_id)
            return "processing", None

    def acquire_generation_gate(self, lecture_id: int):
        """Context manager to gate generation execution.
        Blocks until the generation lock is acquired, guaranteeing at most 1 generation runs at a time.
        """
        return _JobGate(
            coordinator=self,
            job_type="generation",
            lecture_id=lecture_id,
            lock=self._generation_lock,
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
            self._active_transcriptions.discard(lecture_id)
            self._queued_transcriptions.discard(lecture_id)

    def unregister_generation(self, lecture_id: int) -> None:
        """Remove lecture from generation tracking (e.g. if scheduling fails)."""
        with self._lock:
            self._active_generations.discard(lecture_id)
            self._queued_generations.discard(lecture_id)

    def get_status(self) -> Dict[str, Any]:
        """Return snapshot of currently active and queued jobs."""
        with self._lock:
            return {
                "active_transcriptions": list(self._active_transcriptions),
                "queued_transcriptions": list(self._queued_transcriptions),
                "active_generations": list(self._active_generations),
                "queued_generations": list(self._queued_generations),
            }

    def reset(self) -> None:
        """Reset in-memory job coordination state. For test isolation and recovery."""
        with self._lock:
            self._active_transcriptions.clear()
            self._queued_transcriptions.clear()
            self._active_generations.clear()
            self._queued_generations.clear()


class _JobGate:
    """Internal context manager for holding job-type locks and tracking active state."""

    def __init__(self, coordinator: JobCoordinator, job_type: str, lecture_id: int, lock: threading.Lock):
        self.coordinator = coordinator
        self.job_type = job_type
        self.lecture_id = lecture_id
        self.lock = lock

    def __enter__(self):
        # Block until job-type lock is acquired
        self.lock.acquire()
        with self.coordinator._lock:
            if self.job_type == "transcription":
                self.coordinator._queued_transcriptions.discard(self.lecture_id)
                self.coordinator._active_transcriptions.add(self.lecture_id)
            else:
                self.coordinator._queued_generations.discard(self.lecture_id)
                self.coordinator._active_generations.add(self.lecture_id)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            with self.coordinator._lock:
                if self.job_type == "transcription":
                    self.coordinator._active_transcriptions.discard(self.lecture_id)
                    self.coordinator._queued_transcriptions.discard(self.lecture_id)
                else:
                    self.coordinator._active_generations.discard(self.lecture_id)
                    self.coordinator._queued_generations.discard(self.lecture_id)
        finally:
            self.lock.release()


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
    - Only recover jobs whose last recorded update is older than threshold_seconds (default 15 mins).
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
