"""Tests for Job Safety and Recovery (Unit 5).

Covers:
1. In-process concurrency control:
   - At most one transcription job runs at a time.
   - At most one generation job runs at a time.
   - One transcription and one generation can run simultaneously without blocking.
2. Duplicate job submission prevention:
   - Duplicate transcription returns HTTP 409 Conflict.
   - Duplicate generation returns HTTP 409 Conflict.
3. Queued status reporting:
   - HTTP 202 with status="queued" returned when worker is busy.
4. Stale-job recovery:
   - Jobs older than STALE_JOB_TIMEOUT_SECONDS (15 mins) marked failed on startup/recovery.
   - Non-stale processing jobs (< 15 mins) and active jobs left untouched.
   - Preserves informative failure messages for faculty.
5. Retry and lecturer feedback:
   - Safe retry path for failed transcription/generation jobs.
   - Retry by non-owning faculty returns HTTP 403 Forbidden.
   - Error messages and quota reset information exposed cleanly in LectureResponse.
"""

import io
import time
import threading
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db.base import Base
from app.db.session import get_db
from app.core import security
from app.core.config import settings
from app.models.faculty import Faculty
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.services.job_service import (
    JobCoordinator,
    default_job_coordinator,
    recover_stale_jobs,
    DEFAULT_STALE_TIMEOUT_SECONDS,
    PeriodicStaleJobSweeper,
)
from app.services import (
    generation_service,
    transcript_processing_service,
    storage_service,
)


@pytest.fixture
def job_test_setup(monkeypatch):
    """Set up in-memory database and test client with two faculty members and subjects."""
    monkeypatch.setattr(storage_service, "upload_lecture_file", lambda **kw: "lectures/mock.mp3")

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    # Seed Faculty 1 (Turing) and Faculty 2 (Hopper)
    fac1 = Faculty(
        name="Dr. Alan Turing",
        username="turing",
        password_hash=security.hash_password("Pass123!"),
    )
    fac2 = Faculty(
        name="Dr. Grace Hopper",
        username="hopper",
        password_hash=security.hash_password("Pass123!"),
    )
    session.add_all([fac1, fac2])
    session.commit()

    # Seed Subject 1 & Batch 1 owned by Fac 1
    sub1 = Subject(name="Operating Systems", faculty_id=fac1.id)
    session.add(sub1)
    session.commit()

    batch1 = Batch(subject_id=sub1.id, batchname="Section-A")
    session.add(batch1)
    session.commit()

    # Seed Subject 2 & Batch 2 owned by Fac 2
    sub2 = Subject(name="Compilers", faculty_id=fac2.id)
    session.add(sub2)
    session.commit()

    batch2 = Batch(subject_id=sub2.id, batchname="Section-B")
    session.add(batch2)
    session.commit()

    # Seed Lecture 1 under Batch 1 (Fac 1)
    lec1 = Lecture(
        title="Process Scheduling",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="scheduling.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/scheduling.mp3",
        status="uploaded",
    )
    # Seed Lecture 2 under Batch 1 (Fac 1)
    lec2 = Lecture(
        title="Virtual Memory",
        subject_id=sub1.id,
        batch_id=batch1.id,
        faculty_id=fac1.id,
        original_filename="vm.mp3",
        file_type="audio/mpeg",
        file_size=2048,
        storage_path="lectures/vm.mp3",
        status="uploaded",
    )
    session.add_all([lec1, lec2])
    session.commit()

    def override_get_db():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    fac1_token = security.create_access_token({"sub": str(fac1.id), "username": fac1.username, "role": "faculty"})
    fac2_token = security.create_access_token({"sub": str(fac2.id), "username": fac2.username, "role": "faculty"})

    yield {
        "client": client,
        "session": session,
        "fac1": fac1,
        "fac2": fac2,
        "lec1": lec1,
        "lec2": lec2,
        "fac1_headers": {"Authorization": f"Bearer {fac1_token}"},
        "fac2_headers": {"Authorization": f"Bearer {fac2_token}"},
    }

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=engine)


# =============================================================================
# 1. Concurrency Protection & Coordination Unit Tests
# =============================================================================

def test_transcription_mutual_exclusion():
    """Verify at most one transcription job can hold the transcription gate at a time."""
    coord = JobCoordinator()
    events = []

    def job(lec_id: int, hold_time: float):
        with coord.acquire_transcription_gate(lec_id):
            events.append(f"start_{lec_id}")
            time.sleep(hold_time)
            events.append(f"end_{lec_id}")

    t1 = threading.Thread(target=job, args=(1, 0.1))
    t2 = threading.Thread(target=job, args=(2, 0.05))

    t1.start()
    time.sleep(0.02)  # Ensure t1 acquires the gate first
    t2.start()

    t1.join()
    t2.join()

    # t1 must complete entirely before t2 starts
    assert events == ["start_1", "end_1", "start_2", "end_2"]


def test_generation_mutual_exclusion():
    """Verify at most one generation job can hold the generation gate at a time."""
    coord = JobCoordinator()
    events = []

    def job(lec_id: int, hold_time: float):
        with coord.acquire_generation_gate(lec_id):
            events.append(f"start_{lec_id}")
            time.sleep(hold_time)
            events.append(f"end_{lec_id}")

    t1 = threading.Thread(target=job, args=(1, 0.1))
    t2 = threading.Thread(target=job, args=(2, 0.05))

    t1.start()
    time.sleep(0.02)  # Ensure t1 acquires the gate first
    t2.start()

    t1.join()
    t2.join()

    # t1 must complete entirely before t2 starts
    assert events == ["start_1", "end_1", "start_2", "end_2"]


def test_simultaneous_transcription_and_generation():
    """Verify one transcription and one generation can execute simultaneously without blocking each other."""
    coord = JobCoordinator()
    started = []
    both_running = threading.Event()
    release_event = threading.Event()

    def run_transcription():
        with coord.acquire_transcription_gate(1):
            started.append("transcription")
            if "generation" in started:
                both_running.set()
            release_event.wait(timeout=1.0)

    def run_generation():
        with coord.acquire_generation_gate(2):
            started.append("generation")
            if "transcription" in started:
                both_running.set()
            release_event.wait(timeout=1.0)

    t1 = threading.Thread(target=run_transcription)
    t2 = threading.Thread(target=run_generation)

    t1.start()
    t2.start()

    # Both should be inside their respective gates simultaneously
    assert both_running.wait(timeout=0.5), "Transcription and generation failed to run simultaneously"
    release_event.set()

    t1.join()
    t2.join()


# =============================================================================
# 2. Duplicate Job Prevention (HTTP 409 Conflict)
# =============================================================================

def test_duplicate_transcription_rejected_409(job_test_setup, monkeypatch):
    """Verify duplicate submission for the same lecture transcription returns 409 Conflict."""
    client = job_test_setup["client"]
    lec1 = job_test_setup["lec1"]
    headers = job_test_setup["fac1_headers"]

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    # First request: registers successfully
    r1 = client.post(f"/lectures/{lec1.id}/transcribe", headers=headers)
    assert r1.status_code == 202
    assert r1.json()["status"] == "processing"

    # Second request for same lecture while active: returns 409 Conflict
    r2 = client.post(f"/lectures/{lec1.id}/transcribe", headers=headers)
    assert r2.status_code == 409
    assert "already in progress or queued" in r2.json()["detail"].lower()


def test_duplicate_generation_rejected_409(job_test_setup, monkeypatch):
    """Verify duplicate submission for the same lecture generation returns 409 Conflict."""
    client = job_test_setup["client"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    headers = job_test_setup["fac1_headers"]

    # Seed completed transcript
    t = Transcript(lecture_id=lec1.id, raw_text="Valid completed text.", status="completed")
    session.add(t)
    session.commit()

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    # First request: registers successfully
    r1 = client.post(f"/lectures/{lec1.id}/generate", headers=headers)
    assert r1.status_code == 202
    assert r1.json()["status"] == "processing"

    # Second request for same lecture while active: returns 409 Conflict
    r2 = client.post(f"/lectures/{lec1.id}/generate", headers=headers)
    assert r2.status_code == 409
    assert "already in progress or queued" in r2.json()["detail"].lower()


# =============================================================================
# 3. Queued Status in API Response
# =============================================================================

def test_transcription_queued_status_when_worker_busy(job_test_setup, monkeypatch):
    """Verify second lecture transcription returns status='queued' when worker is already processing."""
    client = job_test_setup["client"]
    lec1 = job_test_setup["lec1"]
    lec2 = job_test_setup["lec2"]
    headers = job_test_setup["fac1_headers"]

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    # Lecture 1 starts first
    r1 = client.post(f"/lectures/{lec1.id}/transcribe", headers=headers)
    assert r1.status_code == 202
    assert r1.json()["status"] == "processing"

    # Lecture 2 submitted while Lecture 1 is active -> queued
    r2 = client.post(f"/lectures/{lec2.id}/transcribe", headers=headers)
    assert r2.status_code == 202
    assert r2.json()["status"] == "queued"
    assert "queued" in r2.json()["message"].lower()


def test_generation_queued_status_when_worker_busy(job_test_setup, monkeypatch):
    """Verify second lecture generation returns status='queued' when worker is already processing."""
    client = job_test_setup["client"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    lec2 = job_test_setup["lec2"]
    headers = job_test_setup["fac1_headers"]

    # Seed completed transcripts for both
    t1 = Transcript(lecture_id=lec1.id, raw_text="Valid completed text 1.", status="completed")
    t2 = Transcript(lecture_id=lec2.id, raw_text="Valid completed text 2.", status="completed")
    session.add_all([t1, t2])
    session.commit()

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    # Lecture 1 starts first
    r1 = client.post(f"/lectures/{lec1.id}/generate", headers=headers)
    assert r1.status_code == 202
    assert r1.json()["status"] == "processing"

    # Lecture 2 submitted while Lecture 1 is active -> queued
    r2 = client.post(f"/lectures/{lec2.id}/generate", headers=headers)
    assert r2.status_code == 202
    assert r2.json()["status"] == "queued"
    assert "queued" in r2.json()["message"].lower()


# =============================================================================
# 4. Stale-Job Recovery
# =============================================================================

def test_stale_transcription_recovery(job_test_setup):
    """Verify transcription jobs older than threshold (15m) are recovered to 'failed' with helpful error."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    # Create stale transcript (20 minutes ago)
    twenty_mins_ago = datetime.now(timezone.utc) - timedelta(minutes=20)
    t = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=twenty_mins_ago,
        updated_at=twenty_mins_ago,
    )
    session.add(t)
    session.commit()

    result = recover_stale_jobs(session, threshold_seconds=900)
    assert lec1.id in result["recovered_transcriptions"]

    session.refresh(t)
    assert t.status == "failed"
    assert "server restart" in t.error_message.lower()
    assert "safely retry" in t.error_message.lower()


def test_stale_generation_recovery(job_test_setup):
    """Verify generation jobs older than threshold (15m) are recovered to 'generation_failed' with helpful error."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    twenty_mins_ago = datetime.now(timezone.utc) - timedelta(minutes=20)
    t = Transcript(
        lecture_id=lec1.id,
        raw_text="Completed text",
        status="completed",
        updated_at=twenty_mins_ago,
    )
    lec1.status = "processing_generation"
    session.add(t)
    session.commit()

    result = recover_stale_jobs(session, threshold_seconds=900)
    assert lec1.id in result["recovered_generations"]

    session.refresh(lec1)
    assert lec1.status == "generation_failed"
    assert "server restart" in lec1.generation_error_message.lower()
    assert "safely retry" in lec1.generation_error_message.lower()


def test_non_stale_and_active_jobs_not_marked_failed(job_test_setup):
    """Verify recent jobs (<15m) and jobs active in the coordinator are left untouched."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    lec2 = job_test_setup["lec2"]

    # lec1: recent (2 minutes ago)
    two_mins_ago = datetime.now(timezone.utc) - timedelta(minutes=2)
    t1 = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=two_mins_ago,
        updated_at=two_mins_ago,
    )

    # lec2: old timestamp (30 mins ago) BUT active in coordinator
    thirty_mins_ago = datetime.now(timezone.utc) - timedelta(minutes=30)
    t2 = Transcript(
        lecture_id=lec2.id,
        status="processing",
        created_at=thirty_mins_ago,
        updated_at=thirty_mins_ago,
    )
    session.add_all([t1, t2])
    session.commit()

    # Mark lec2 as active in coordinator
    coord = JobCoordinator()
    coord.register_transcription(lec2.id)

    result = recover_stale_jobs(session, threshold_seconds=900, coordinator=coord)

    # Neither should be recovered
    assert lec1.id not in result["recovered_transcriptions"]
    assert lec2.id not in result["recovered_transcriptions"]

    session.refresh(t1)
    session.refresh(t2)
    assert t1.status == "processing"
    assert t2.status == "processing"


def test_completed_and_broadcast_jobs_never_modified_by_recovery(job_test_setup):
    """Verify finished jobs ('completed', 'draft', 'broadcast') are completely immune from recovery."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    lec2 = job_test_setup["lec2"]

    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    t1 = Transcript(
        lecture_id=lec1.id,
        status="completed",
        raw_text="Done",
        created_at=hour_ago,
        updated_at=hour_ago,
    )
    lec1.status = "draft"
    lec2.status = "broadcast"
    session.add(t1)
    session.commit()

    result = recover_stale_jobs(session, threshold_seconds=900)
    assert result["recovered_transcriptions"] == []
    assert result["recovered_generations"] == []

    session.refresh(t1)
    session.refresh(lec1)
    session.refresh(lec2)
    assert t1.status == "completed"
    assert lec1.status == "draft"
    assert lec2.status == "broadcast"


# =============================================================================
# 5. Retry Paths & Authorization
# =============================================================================

def test_failed_transcription_retry_succeeds(job_test_setup, monkeypatch):
    """Verify a failed transcription can be retried successfully by the owning faculty."""
    client = job_test_setup["client"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    headers = job_test_setup["fac1_headers"]

    t = Transcript(
        lecture_id=lec1.id,
        status="failed",
        error_message="Previous timeout",
    )
    session.add(t)
    session.commit()

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    response = client.post(f"/lectures/{lec1.id}/transcribe", headers=headers)
    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    mock_add_task.assert_called_once()


def test_failed_generation_retry_succeeds(job_test_setup, monkeypatch):
    """Verify a failed generation can be retried successfully by the owning faculty."""
    client = job_test_setup["client"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    headers = job_test_setup["fac1_headers"]

    t = Transcript(
        lecture_id=lec1.id,
        raw_text="Valid completed text.",
        status="completed",
    )
    session.add(t)
    lec1.status = "generation_failed"
    lec1.generation_error_message = "Previous Groq quota limit error"
    session.commit()

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    response = client.post(f"/lectures/{lec1.id}/generate", headers=headers)
    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    mock_add_task.assert_called_once()


def test_retry_other_faculty_lecture_forbidden(job_test_setup):
    """Verify attempting to retry transcription or generation on another faculty's lecture returns 403."""
    client = job_test_setup["client"]
    lec1 = job_test_setup["lec1"]
    fac2_headers = job_test_setup["fac2_headers"]

    # Transcription retry attempt by fac2
    r_tr = client.post(f"/lectures/{lec1.id}/transcribe", headers=fac2_headers)
    assert r_tr.status_code == 403
    assert r_tr.json()["detail"] == "Access denied for this lecture"

    # Generation retry attempt by fac2
    r_gen = client.post(f"/lectures/{lec1.id}/generate", headers=fac2_headers)
    assert r_gen.status_code == 403
    assert r_gen.json()["detail"] == "Access denied for this lecture"


# =============================================================================
# 6. Error Message and Quota Reset Display
# =============================================================================

def test_generation_error_message_serialized_in_lecture_response(job_test_setup):
    """Verify generation_error_message is exposed in GET /lectures/{id} response."""
    client = job_test_setup["client"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    headers = job_test_setup["fac1_headers"]

    quota_msg = (
        "AI provider daily token quota exceeded (Limit: 100,000). "
        "Daily quota resets in approximately 4 hour(s) 15 minute(s). "
        "Please try again after the reset."
    )
    lec1.status = "generation_failed"
    lec1.generation_error_message = quota_msg
    session.commit()

    response = client.get(f"/lectures/{lec1.id}", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["generation_error_message"] == quota_msg
    assert "Daily quota resets in approximately 4 hour(s)" in data["generation_error_message"]

# =============================================================================
# 7. Unit 5 Follow-up: FIFO Queue Ordering, Exception Cleanup & Heartbeats
# =============================================================================

def test_fifo_queue_ordering_strictly_preserved():
    """Verify that queued jobs are scheduled and executed in strict FIFO order."""
    coord = JobCoordinator()
    execution_order = []

    def worker(jid: int, duration: float):
        coord.register_transcription(jid)
        with coord.acquire_transcription_gate(jid):
            time.sleep(duration)
            execution_order.append(jid)

    t1 = threading.Thread(target=worker, args=(101, 0.08))
    t2 = threading.Thread(target=worker, args=(102, 0.04))
    t3 = threading.Thread(target=worker, args=(103, 0.04))

    t1.start()
    time.sleep(0.01)  # Ensure 101 registers and starts first
    t2.start()
    time.sleep(0.01)  # Ensure 102 registers before 103
    t3.start()

    t1.join()
    t2.join()
    t3.join()

    # Must execute in exact registration FIFO order: 101, then 102, then 103
    assert execution_order == [101, 102, 103]
    status = coord.get_status()
    assert status["active_transcriptions"] == []
    assert status["queued_transcriptions"] == []


def test_exception_cleanup_does_not_strand_fifo_queue():
    """Verify that an exception in an active job cleanly unblocks and advances queued jobs."""
    coord = JobCoordinator()
    execution_log = []

    def failing_worker(jid: int):
        coord.register_generation(jid)
        try:
            with coord.acquire_generation_gate(jid):
                time.sleep(0.04)
                raise RuntimeError("Simulated unexpected provider crash")
        except RuntimeError:
            execution_log.append(f"{jid}_failed")

    def normal_worker(jid: int):
        coord.register_generation(jid)
        with coord.acquire_generation_gate(jid):
            time.sleep(0.04)
            execution_log.append(f"{jid}_succeeded")

    t1 = threading.Thread(target=failing_worker, args=(201,))
    t2 = threading.Thread(target=normal_worker, args=(202,))

    t1.start()
    time.sleep(0.01)
    t2.start()

    t1.join()
    t2.join()

    assert execution_log == ["201_failed", "202_succeeded"]
    status = coord.get_status()
    assert status["active_generations"] == []
    assert status["queued_generations"] == []


def test_legitimate_long_running_job_with_heartbeat_not_marked_stale(job_test_setup):
    """Verify that a 50-minute job with continuous progress heartbeats is NOT falsely marked stale."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    started_50m_ago = now - timedelta(minutes=50)
    heartbeat_5m_ago = now - timedelta(minutes=5)

    # Transcript started 50 mins ago, but heartbeat was touched 5 mins ago
    t = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=started_50m_ago,
        updated_at=heartbeat_5m_ago,
    )
    session.add(t)
    session.commit()

    # Threshold is 30 minutes (1800s)
    result = recover_stale_jobs(session, threshold_seconds=1800, now_utc=now)
    assert result["recovered_transcriptions"] == []
    assert result["unmodified_transcriptions"] == [lec1.id]

    session.refresh(t)
    assert t.status == "processing"  # Untouched!


def test_stale_job_without_heartbeat_recovered_after_30_minutes(job_test_setup):
    """Verify that an abandoned job with no heartbeat for > 30 minutes IS recovered."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(minutes=35)

    t = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=stale_time,
        updated_at=stale_time,
    )
    session.add(t)
    session.commit()

    result = recover_stale_jobs(session, threshold_seconds=1800, now_utc=now)
    assert result["recovered_transcriptions"] == [lec1.id]

    session.refresh(t)
    assert t.status == "failed"
    assert "timed out or was interrupted" in t.error_message


def test_queue_status_inspection_and_unregistration():
    """Verify get_status returns queued lists in FIFO order and unregister cleans up cleanly."""
    coord = JobCoordinator()

    # Register 3 transcription jobs
    s1, _ = coord.register_transcription(10)
    s2, _ = coord.register_transcription(20)
    s3, _ = coord.register_transcription(30)

    assert s1 == "processing"
    assert s2 == "queued"
    assert s3 == "queued"

    status = coord.get_status()
    assert status["active_transcriptions"] == [10]
    assert status["queued_transcriptions"] == [20, 30]

    # Unregister job 20 (e.g. cancelled or scheduling failed)
    coord.unregister_transcription(20)
    status2 = coord.get_status()
    assert status2["queued_transcriptions"] == [30]

    coord.reset()
    status3 = coord.get_status()
    assert status3["active_transcriptions"] == []
    assert status3["queued_transcriptions"] == []


def test_fifo_queue_strictly_blocks_out_of_order_acquisition():
    """Verify that even if condition variable awakens a trailing waiter first, it cannot acquire ahead of the head."""
    coord = JobCoordinator()
    execution_order = []

    # Register active job 100, then queued 101, then queued 102
    coord.register_transcription(100)
    coord.register_transcription(101)
    coord.register_transcription(102)

    def worker(jid: int):
        with coord.acquire_transcription_gate(jid):
            execution_order.append(jid)

    # Active job 100 enters gate
    with coord.acquire_transcription_gate(100):
        # Start workers for 101 and 102
        t101 = threading.Thread(target=worker, args=(101,))
        t102 = threading.Thread(target=worker, args=(102,))
        t101.start()
        time.sleep(0.01)
        t102.start()
        time.sleep(0.02)
        execution_order.append(100)

    t101.join()
    t102.join()

    # Must be 100, then 101, then 102
    assert execution_order == [100, 101, 102]


def test_default_stale_timeout_is_300_seconds():
    """Verify DEFAULT_STALE_TIMEOUT_SECONDS and config.STALE_JOB_TIMEOUT_SECONDS are 300 seconds (5m)."""
    assert DEFAULT_STALE_TIMEOUT_SECONDS == 300
    assert getattr(settings, "STALE_JOB_TIMEOUT_SECONDS", None) == 300


def test_stale_transcription_recovered_after_5_minutes_default_threshold(job_test_setup):
    """Verify transcription older than 5 minutes (300s) is recovered using default threshold."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(seconds=360)  # 6 minutes ago

    t = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=stale_time,
        updated_at=stale_time,
    )
    session.add(t)
    session.commit()

    # Call with default threshold (no threshold_seconds provided)
    result = recover_stale_jobs(session, now_utc=now)
    assert lec1.id in result["recovered_transcriptions"]

    session.refresh(t)
    assert t.status == "failed"
    assert "server restart" in t.error_message.lower()


def test_stale_generation_recovered_after_5_minutes_default_threshold(job_test_setup):
    """Verify generation older than 5 minutes (300s) is recovered to generation_failed using default threshold."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(seconds=360)  # 6 minutes ago

    t = Transcript(
        lecture_id=lec1.id,
        raw_text="Completed text",
        status="completed",
        updated_at=stale_time,
    )
    lec1.status = "processing_generation"
    session.add(t)
    session.commit()

    # Call with default threshold (no threshold_seconds provided)
    result = recover_stale_jobs(session, now_utc=now)
    assert lec1.id in result["recovered_generations"]

    session.refresh(lec1)
    assert lec1.status == "generation_failed"
    assert "server restart" in lec1.generation_error_message.lower()


def test_active_job_within_5_minutes_not_recovered(job_test_setup):
    """Verify job with heartbeat within 5 minutes (e.g. 2 minutes ago) is NOT recovered."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    started_20m_ago = now - timedelta(minutes=20)
    heartbeat_2m_ago = now - timedelta(minutes=2)  # 120s ago < 300s

    t = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=started_20m_ago,
        updated_at=heartbeat_2m_ago,
    )
    session.add(t)
    session.commit()

    result = recover_stale_jobs(session, now_utc=now)
    assert result["recovered_transcriptions"] == []
    assert result["unmodified_transcriptions"] == [lec1.id]

    session.refresh(t)
    assert t.status == "processing"


def test_terminal_and_unaffected_states_preserved_under_5_minute_threshold(job_test_setup):
    """Verify completed, draft, broadcast, and already failed records older than 5 minutes are unaffected."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    old_time = now - timedelta(minutes=45)

    lec1.status = "broadcast"
    t = Transcript(
        lecture_id=lec1.id,
        raw_text="Permanent transcript",
        status="completed",
        created_at=old_time,
        updated_at=old_time,
    )
    session.add(t)
    session.commit()

    result = recover_stale_jobs(session, now_utc=now)
    assert result["recovered_transcriptions"] == []
    assert result["recovered_generations"] == []

    session.refresh(lec1)
    session.refresh(t)
    assert lec1.status == "broadcast"
    assert t.status == "completed"


def test_periodic_stale_job_sweeper_lifecycle():
    """Verify PeriodicStaleJobSweeper start, is_running, and clean stop."""
    mock_factory = MagicMock()
    sweeper = PeriodicStaleJobSweeper(
        session_factory=mock_factory,
        interval_seconds=10.0,
    )
    assert not sweeper.is_running()

    sweeper.start()
    assert sweeper.is_running()

    sweeper.stop(timeout=2.0)
    assert not sweeper.is_running()


def test_periodic_stale_job_sweeper_sweep_once_execution(job_test_setup):
    """Verify PeriodicStaleJobSweeper.sweep_once executes recovery and closes session cleanly."""
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    lec1_id = lec1.id

    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(seconds=400)

    t = Transcript(
        lecture_id=lec1_id,
        status="processing",
        created_at=stale_time,
        updated_at=stale_time,
    )
    session.add(t)
    session.commit()

    # Create a separate session factory that uses the same SQLite engine
    TestingSessionLocal = sessionmaker(bind=session.get_bind(), autocommit=False, autoflush=False)

    coord = JobCoordinator()
    sweeper = PeriodicStaleJobSweeper(
        session_factory=TestingSessionLocal,
        coordinator=coord,
        threshold_seconds=300,
    )

    result = sweeper.sweep_once(now_utc=now)
    assert lec1_id in result["recovered_transcriptions"]

    session.refresh(t)
    assert t.status == "failed"


def test_interrupted_job_initially_younger_than_threshold_recovered_later_while_active_job_protected(job_test_setup):
    """Verify an interrupted job younger than threshold at restart is untouched at T0,
    but recovered at T1 when threshold is exceeded, while genuinely active jobs remain protected.
    """
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    lec2 = job_test_setup["lec2"]

    now = datetime.now(timezone.utc)
    # Job 1 was interrupted 2 minutes (120s) before startup
    t1_time = now - timedelta(seconds=120)
    t1 = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=t1_time,
        updated_at=t1_time,
    )

    # Job 2 is actively running on current instance with coordinator registration
    coord = JobCoordinator()
    status, _ = coord.register_transcription(lec2.id)
    assert status == "processing"

    t2 = Transcript(
        lecture_id=lec2.id,
        status="processing",
        created_at=now - timedelta(seconds=30),
        updated_at=now - timedelta(seconds=10),
    )
    session.add_all([t1, t2])
    session.commit()

    # SWEEP 1 at T0 (e.g. startup):
    # Job 1 is 120s old (< 300s threshold) -> NOT recovered
    # Job 2 is active in coordinator -> NOT recovered
    sweep_t0 = recover_stale_jobs(session, threshold_seconds=300, now_utc=now, coordinator=coord)
    assert sweep_t0["recovered_transcriptions"] == []
    assert lec1.id in sweep_t0["unmodified_transcriptions"]
    assert lec2.id in sweep_t0["unmodified_transcriptions"]

    session.refresh(t1)
    session.refresh(t2)
    assert t1.status == "processing"
    assert t2.status == "processing"

    # SWEEP 2 at T1 = T0 + 240s (now Job 1 is 120s + 240s = 360s old > 300s):
    later = now + timedelta(seconds=240)
    sweep_t1 = recover_stale_jobs(session, threshold_seconds=300, now_utc=later, coordinator=coord)

    # Job 1 is recovered because it is stale (> 300s) and not in coordinator
    assert lec1.id in sweep_t1["recovered_transcriptions"]
    session.refresh(t1)
    assert t1.status == "failed"
    assert "server restart" in t1.error_message.lower()

    # Job 2 is STILL active in coordinator -> NEVER recovered, remains protected
    assert lec2.id in sweep_t1["unmodified_transcriptions"]
    assert lec2.id not in sweep_t1["recovered_transcriptions"]
    session.refresh(t2)
    assert t2.status == "processing"


def test_interrupted_generation_initially_younger_than_threshold_recovered_later_while_active_job_protected(job_test_setup):
    """Verify interrupted generation younger than threshold at restart is untouched at T0,
    recovered at T1, while an active generation job in coordinator remains protected.
    """
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]
    lec2 = job_test_setup["lec2"]

    now = datetime.now(timezone.utc)
    t1_time = now - timedelta(seconds=100)

    # Lecture 1: interrupted generation (not in coordinator)
    lec1.status = "processing_generation"
    tr1 = Transcript(
        lecture_id=lec1.id,
        raw_text="Done transcript",
        status="completed",
        updated_at=t1_time,
    )

    # Lecture 2: actively running generation (registered in coordinator)
    coord = JobCoordinator()
    status, _ = coord.register_generation(lec2.id)
    assert status == "processing"

    lec2.status = "processing_generation"
    tr2 = Transcript(
        lecture_id=lec2.id,
        raw_text="Done transcript 2",
        status="completed",
        updated_at=now - timedelta(seconds=15),
    )
    session.add_all([tr1, tr2])
    session.commit()

    # SWEEP 1 at T0:
    sweep_t0 = recover_stale_jobs(session, threshold_seconds=300, now_utc=now, coordinator=coord)
    assert sweep_t0["recovered_generations"] == []
    assert lec1.id in sweep_t0["unmodified_generations"]
    assert lec2.id in sweep_t0["unmodified_generations"]

    session.refresh(lec1)
    session.refresh(lec2)
    assert lec1.status == "processing_generation"
    assert lec2.status == "processing_generation"

    # SWEEP 2 at T1 = T0 + 250s (lec1 elapsed = 350s > 300s):
    later = now + timedelta(seconds=250)
    sweep_t1 = recover_stale_jobs(session, threshold_seconds=300, now_utc=later, coordinator=coord)

    assert lec1.id in sweep_t1["recovered_generations"]
    session.refresh(lec1)
    assert lec1.status == "generation_failed"
    assert "server restart" in lec1.generation_error_message.lower()

    # Job 2 active in coordinator -> protected
    assert lec2.id in sweep_t1["unmodified_generations"]
    session.refresh(lec2)
    assert lec2.status == "processing_generation"


def test_opportunistic_recovery_on_retry_transcription_when_stale_vs_blocked_when_recent(job_test_setup, monkeypatch):
    """Verify that retrying transcription for an interrupted stale job (> 300s) opportunistically recovers it,
    while a recent interrupted job (< 300s) correctly returns HTTP 409 Conflict until it times out.
    """
    client = job_test_setup["client"]
    fac1_headers = job_test_setup["fac1_headers"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    recent_time = now - timedelta(seconds=60)  # Only 1 minute ago

    t = Transcript(
        lecture_id=lec1.id,
        status="processing",
        created_at=recent_time,
        updated_at=recent_time,
    )
    session.add(t)
    session.commit()

    default_job_coordinator.reset()

    # 1. Attempt retry when recent (< 300s) -> Must return 409 Conflict
    resp_recent = client.post(f"/lectures/{lec1.id}/transcribe", headers=fac1_headers)
    assert resp_recent.status_code == 409
    assert "in progress or queued" in resp_recent.json()["detail"]

    # 2. Advance time on record to stale (> 300s ago)
    t.updated_at = now - timedelta(seconds=400)
    session.commit()

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    resp_stale = client.post(f"/lectures/{lec1.id}/transcribe", headers=fac1_headers)
    assert resp_stale.status_code == 202
    assert resp_stale.json()["status"] == "processing"

    default_job_coordinator.reset()


def test_opportunistic_recovery_on_retry_generation_when_stale_vs_blocked_when_recent(job_test_setup, monkeypatch):
    """Verify that retrying generation for an interrupted stale job (> 300s) opportunistically recovers it,
    while a recent interrupted job (< 300s) returns HTTP 409 Conflict until it times out.
    """
    client = job_test_setup["client"]
    fac1_headers = job_test_setup["fac1_headers"]
    session = job_test_setup["session"]
    lec1 = job_test_setup["lec1"]

    now = datetime.now(timezone.utc)
    recent_time = now - timedelta(seconds=60)

    lec1.status = "processing_generation"
    t = Transcript(
        lecture_id=lec1.id,
        raw_text="Completed transcription for generation test",
        status="completed",
        updated_at=recent_time,
    )
    session.add(t)
    session.commit()

    default_job_coordinator.reset()

    # 1. Attempt retry when recent (< 300s) -> Must return 409 Conflict
    resp_recent = client.post(f"/lectures/{lec1.id}/generate", headers=fac1_headers)
    assert resp_recent.status_code == 409
    assert "in progress or queued" in resp_recent.json()["detail"]

    # 2. Advance time on record to stale (> 300s ago)
    t.updated_at = now - timedelta(seconds=400)
    session.commit()

    mock_add_task = MagicMock()
    monkeypatch.setattr("fastapi.BackgroundTasks.add_task", mock_add_task)

    resp_stale = client.post(f"/lectures/{lec1.id}/generate", headers=fac1_headers)
    assert resp_stale.status_code == 202

    default_job_coordinator.reset()
