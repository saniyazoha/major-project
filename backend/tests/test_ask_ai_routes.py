import json
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db.base import Base
from app.db.session import get_db
from app.models.faculty import Faculty
from app.models.student import Student
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.enrollment import Enrollment
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from datetime import datetime, timezone
from app.core import security
from app.core.config import settings
from app.services.generation_service import GenerationError


@pytest.fixture
def ask_ai_setup():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    # Seed Faculty (Turing)
    fac = Faculty(
        name="Dr. Alan Turing",
        username="turing",
        password_hash=security.hash_password("Pass123!"),
    )
    session.add(fac)
    session.commit()

    # Seed Student 1 (Ada - Enrolled) and Student 2 (Charles - Non-enrolled)
    stu_enrolled = Student(
        name="Ada Lovelace",
        rollno="CS101",
        username="ada",
        password_hash=security.hash_password("Pass123!"),
    )
    stu_not_enrolled = Student(
        name="Charles Babbage",
        rollno="CS102",
        username="charles",
        password_hash=security.hash_password("Pass123!"),
    )
    session.add_all([stu_enrolled, stu_not_enrolled])
    session.commit()

    # Subject & Batch
    sub = Subject(name="Operating Systems", faculty_id=fac.id)
    session.add(sub)
    session.commit()

    batch = Batch(subject_id=sub.id, batchname="Batch-A")
    session.add(batch)
    session.commit()

    # Enroll Ada into Batch-A
    enrollment = Enrollment(batch_id=batch.id, student_id=stu_enrolled.id)
    session.add(enrollment)
    session.commit()

    # Broadcast Lecture
    lec_broadcast = Lecture(
        title="CPU Scheduling",
        subject_id=sub.id,
        batch_id=batch.id,
        faculty_id=fac.id,
        original_filename="cpu.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/cpu.mp3",
        status="broadcast",
    )
    # Draft Lecture (non-broadcast)
    lec_draft = Lecture(
        title="Memory Management",
        subject_id=sub.id,
        batch_id=batch.id,
        faculty_id=fac.id,
        original_filename="memory.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/memory.mp3",
        status="draft",
    )
    session.add_all([lec_broadcast, lec_draft])
    session.commit()

    # Completed Transcript for broadcast lecture
    transcript_completed = Transcript(
        lecture_id=lec_broadcast.id,
        raw_text="Raw lecture transcript about CPU scheduling. It covers round robin, preemption, paging, virtual memory, SJF, and semaphores.",
        corrected_text="Corrected lecture transcript about round robin scheduling. It covers CPU scheduling, preemption, paging, virtual memory, SJF, and semaphore synchronization in operating systems.",
        status="completed",
    )
    session.add(transcript_completed)
    session.commit()

    # Override get_db dependency
    def _get_db_override():
        try:
            yield session
        finally:
            pass

    app.dependency_overrides[get_db] = _get_db_override
    client = TestClient(app)

    # Tokens
    token_enrolled = security.create_access_token({"sub": str(stu_enrolled.id), "username": "ada", "role": "student"})
    token_not_enrolled = security.create_access_token({"sub": str(stu_not_enrolled.id), "username": "charles", "role": "student"})
    token_faculty = security.create_access_token({"sub": str(fac.id), "username": "turing", "role": "faculty"})

    yield {
        "client": client,
        "session": session,
        "faculty": fac,
        "student_enrolled": stu_enrolled,
        "student_not_enrolled": stu_not_enrolled,
        "lecture_broadcast": lec_broadcast,
        "lecture_draft": lec_draft,
        "transcript_completed": transcript_completed,
        "headers_enrolled": {"Authorization": f"Bearer {token_enrolled}"},
        "headers_not_enrolled": {"Authorization": f"Bearer {token_not_enrolled}"},
        "headers_faculty": {"Authorization": f"Bearer {token_faculty}"},
    }

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=engine)


def test_ask_ai_enrolled_student_broadcast_lecture_success(ask_ai_setup):
    """Test 1: Enrolled student can ask AI about a broadcast lecture with completed transcript."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    mock_llm_response = json.dumps({"answer": "Round robin assigns time slices to each process."})

    with patch("app.services.generation_service.call_groq_llm", return_value=mock_llm_response):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is round robin?"},
            headers=headers,
        )

    assert res.status_code == 200
    data = res.json()
    assert data["answer"] == "Round robin assigns time slices to each process."


def test_ask_ai_non_enrolled_student_forbidden(ask_ai_setup):
    """Test 2: Non-enrolled student cannot ask about the lecture."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_not_enrolled"]

    res = client.post(
        f"/lectures/{lec_id}/ask-ai",
        json={"question": "What is round robin?"},
        headers=headers,
    )

    assert res.status_code == 403
    assert "Access denied" in res.json()["detail"]


def test_ask_ai_non_broadcast_lecture_forbidden(ask_ai_setup):
    """Test 3: Student cannot ask about a non-broadcast (draft/uploaded) lecture."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_draft"].id
    headers = ask_ai_setup["headers_enrolled"]

    res = client.post(
        f"/lectures/{lec_id}/ask-ai",
        json={"question": "Explain memory management."},
        headers=headers,
    )

    assert res.status_code == 403
    assert "Access denied" in res.json()["detail"]


def test_ask_ai_missing_transcript_conflict(ask_ai_setup):
    """Test 4: Missing transcript returns 409 Conflict."""
    client = ask_ai_setup["client"]
    session = ask_ai_setup["session"]
    fac = ask_ai_setup["faculty"]
    lec_broadcast = ask_ai_setup["lecture_broadcast"]
    headers = ask_ai_setup["headers_enrolled"]

    # Create another broadcast lecture without a transcript
    no_trans_lec = Lecture(
        title="Deadlocks",
        subject_id=lec_broadcast.subject_id,
        batch_id=lec_broadcast.batch_id,
        faculty_id=fac.id,
        original_filename="deadlock.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/deadlock.mp3",
        status="broadcast",
    )
    session.add(no_trans_lec)
    session.commit()

    res = client.post(
        f"/lectures/{no_trans_lec.id}/ask-ai",
        json={"question": "What is deadlock?"},
        headers=headers,
    )

    assert res.status_code == 409
    assert "Transcript is missing or not completed" in res.json()["detail"]


def test_ask_ai_incomplete_transcript_status_conflict(ask_ai_setup):
    """Test 5: Transcript with incomplete (processing/failed) status returns 409 Conflict."""
    client = ask_ai_setup["client"]
    session = ask_ai_setup["session"]
    fac = ask_ai_setup["faculty"]
    lec_broadcast = ask_ai_setup["lecture_broadcast"]
    headers = ask_ai_setup["headers_enrolled"]

    proc_lec = Lecture(
        title="Concurrency",
        subject_id=lec_broadcast.subject_id,
        batch_id=lec_broadcast.batch_id,
        faculty_id=fac.id,
        original_filename="conc.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/conc.mp3",
        status="broadcast",
    )
    session.add(proc_lec)
    session.commit()

    proc_trans = Transcript(
        lecture_id=proc_lec.id,
        raw_text="Processing text...",
        status="processing",
    )
    session.add(proc_trans)
    session.commit()

    res = client.post(
        f"/lectures/{proc_lec.id}/ask-ai",
        json={"question": "What is concurrency?"},
        headers=headers,
    )

    assert res.status_code == 409
    assert "Transcript is missing or not completed" in res.json()["detail"]


def test_ask_ai_authentication_enforced(ask_ai_setup):
    """Test 6: Authentication is enforced (unauthenticated requests rejected)."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id

    res = client.post(
        f"/lectures/{lec_id}/ask-ai",
        json={"question": "What is scheduling?"},
    )

    assert res.status_code == 401
    assert "Not authenticated" in res.json()["detail"]


def test_ask_ai_uses_corrected_transcript_when_present(ask_ai_setup):
    """Test 7: Uses corrected_text when corrected_text exists."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Answer based on corrected text."}))

    with patch("app.services.generation_service.call_groq_llm", mock_llm):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "Explain round robin"},
            headers=headers,
        )

    assert res.status_code == 200
    mock_llm.assert_called_once()
    prompt_used = mock_llm.call_args[0][0]
    assert "Corrected lecture transcript about round robin scheduling." in prompt_used
    assert "Raw lecture transcript" not in prompt_used


def test_ask_ai_falls_back_to_raw_transcript_when_corrected_is_none(ask_ai_setup):
    """Test 8: Falls back to raw_text when corrected_text is None."""
    client = ask_ai_setup["client"]
    session = ask_ai_setup["session"]
    transcript = ask_ai_setup["transcript_completed"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    # Set corrected_text to None
    transcript.corrected_text = None
    session.commit()

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Answer based on raw text."}))

    with patch("app.services.generation_service.call_groq_llm", mock_llm):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "Explain CPU scheduling from raw transcript"},
            headers=headers,
        )

    assert res.status_code == 200
    mock_llm.assert_called_once()
    prompt_used = mock_llm.call_args[0][0]
    assert "Raw lecture transcript about CPU scheduling." in prompt_used


def test_ask_ai_llm_failure_returns_500(ask_ai_setup):
    """Test 9: LLM failure is caught and converted to 500 HTTP exception."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    with patch("app.services.generation_service.call_groq_llm", side_effect=GenerationError("Groq API timeout")):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is round robin?"},
            headers=headers,
        )

    assert res.status_code == 500
    assert "LLM generation failed" in res.json()["detail"]


def test_ask_ai_faculty_forbidden(ask_ai_setup):
    """Test 10: Faculty/non-student cannot use the student Ask AI endpoint."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_faculty"]

    res = client.post(
        f"/lectures/{lec_id}/ask-ai",
        json={"question": "Can faculty ask AI?"},
        headers=headers,
    )

    assert res.status_code == 403
    assert "Student access required" in res.json()["detail"]


def test_ask_ai_empty_question_bad_request(ask_ai_setup):
    """Test 11: Empty or whitespace question returns 400 Bad Request."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    res = client.post(
        f"/lectures/{lec_id}/ask-ai",
        json={"question": "   "},
        headers=headers,
    )

    assert res.status_code == 400
    assert "Question text cannot be empty" in res.json()["detail"]


def test_ask_ai_empty_transcript_text_returns_409(ask_ai_setup):
    """Test 12: Completed transcript status with empty text returns 409 Conflict."""
    client = ask_ai_setup["client"]
    session = ask_ai_setup["session"]
    fac = ask_ai_setup["faculty"]
    lec_broadcast = ask_ai_setup["lecture_broadcast"]
    headers = ask_ai_setup["headers_enrolled"]

    empty_lec = Lecture(
        title="Empty Transcript Lecture",
        subject_id=lec_broadcast.subject_id,
        batch_id=lec_broadcast.batch_id,
        faculty_id=fac.id,
        original_filename="empty.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/empty.mp3",
        status="broadcast",
    )
    session.add(empty_lec)
    session.commit()

    empty_trans = Transcript(
        lecture_id=empty_lec.id,
        raw_text="   ",
        corrected_text="   ",
        status="completed",
    )
    session.add(empty_trans)
    session.commit()

    res = client.post(
        f"/lectures/{empty_lec.id}/ask-ai",
        json={"question": "What is covered in this empty lecture?"},
        headers=headers,
    )

    assert res.status_code == 409
    assert "Transcript is empty or unavailable" in res.json()["detail"]


def test_ask_ai_prompt_grounding_and_anti_hallucination_instructions(ask_ai_setup):
    """Test 13: Prompt construction verifies transcript grounding and anti-hallucination rules."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    with patch("app.services.generation_service.call_groq_llm", return_value='{"answer": "Grounded response."}') as mock_llm:
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is preemption in OS?"},
            headers=headers,
        )

    assert res.status_code == 200
    mock_llm.assert_called_once()
    called_prompt = mock_llm.call_args[0][0]
    called_system_prompt = mock_llm.call_args[1].get("system_prompt")

    # Verify prompt contains mandatory grounding instructions
    assert "MANDATORY INSTRUCTIONS & GROUNDING RULES" in called_prompt
    assert "Answer the student's question accurately using ONLY the information directly provided" in called_prompt
    assert "The lecture transcript does not contain enough information to answer this question" in called_prompt
    assert "Do NOT invent facts, extrapolate beyond what is stated" in called_prompt
    assert "What is preemption in OS?" in called_prompt

    # Verify strict system prompt
    assert called_system_prompt is not None
    assert "strict, lecture-specific educational AI assistant" in called_system_prompt
    assert "never invent facts" in called_system_prompt


def test_ask_ai_resilient_parsing_markdown_code_fences(ask_ai_setup):
    """Test 14: Resilient parsing handles markdown code block formatting gracefully."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    markdown_response = '```json\n{\n  "answer": "Paging divides physical memory into fixed frames."\n}\n```'

    with patch("app.services.generation_service.call_groq_llm", return_value=markdown_response):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is paging?"},
            headers=headers,
        )

    assert res.status_code == 200
    assert res.json()["answer"] == "Paging divides physical memory into fixed frames."


def test_ask_ai_resilient_parsing_plain_text(ask_ai_setup):
    """Test 15: Resilient parsing falls back cleanly if LLM provides plain text."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    plain_response = "Virtual memory uses paging to simulate physical memory."

    with patch("app.services.generation_service.call_groq_llm", return_value=plain_response):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is virtual memory?"},
            headers=headers,
        )

    assert res.status_code == 200
    assert res.json()["answer"] == "Virtual memory uses paging to simulate physical memory."


def test_ask_ai_resilient_parsing_embedded_json_object(ask_ai_setup):
    """Test 16: Resilient parsing extracts embedded JSON from conversational chatter."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    chatter_response = 'Here is the requested information:\n{"answer": "SJF minimizes average waiting time.", "extra": 123}\nHope this helps!'

    with patch("app.services.generation_service.call_groq_llm", return_value=chatter_response):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "Why use SJF?"},
            headers=headers,
        )

    assert res.status_code == 200
    assert res.json()["answer"] == "SJF minimizes average waiting time."


def test_ask_ai_sanitized_500_error_hides_sensitive_traceback(ask_ai_setup):
    """Test 17: Provider error messages and sensitive details are concealed from users on 500."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    sensitive_error = GenerationError("secret_groq_api_key_abc123: internal stack trace at https://api.groq.com")

    with patch("app.services.generation_service.call_groq_llm", side_effect=sensitive_error):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is semaphore?"},
            headers=headers,
        )

    assert res.status_code == 500
    detail = res.json()["detail"]
    assert "LLM generation failed" in detail
    assert "secret_groq_api_key_abc123" not in detail
    assert "api.groq.com" not in detail


# ============================================================================
# Unit 4 Tests: Model Isolation, Question Limits, and Retrieved-Context Grounding
# ============================================================================

def test_ask_ai_uses_separate_model_configuration(ask_ai_setup, monkeypatch):
    """Verify Ask AI requests use GROQ_ASK_AI_MODEL, isolated from GROQ_LLM_MODEL."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    monkeypatch.setattr(settings, "GROQ_LLM_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(settings, "GROQ_ASK_AI_MODEL", "openai/gpt-oss-20b")

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Isolated model answer."}))

    with patch("app.services.generation_service.call_groq_llm", mock_llm):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "What is round robin?"},
            headers=headers,
        )

    assert res.status_code == 200
    mock_llm.assert_called_once()
    called_model = mock_llm.call_args[1].get("model")
    assert called_model == "openai/gpt-oss-20b"
    assert called_model != settings.GROQ_LLM_MODEL


def test_ask_ai_does_not_consume_or_block_lecture_generation_quota(ask_ai_setup):
    """Verify Ask AI functions even when lecture generation coordinator has exhausted daily quota."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    from app.services.generation_service import default_groq_coordinator
    # Simulate lecture generation daily quota exhausted
    default_groq_coordinator.record_daily_quota_exhaustion(delay_seconds=3600.0, model=settings.GROQ_LLM_MODEL)

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Answer during generation quota lockout."}))

    with patch("app.services.generation_service.call_groq_llm", mock_llm):
        res = client.post(
            f"/lectures/{lec_id}/ask-ai",
            json={"question": "Explain round robin"},
            headers=headers,
        )

    # Ask AI succeeds because its coordinator is completely isolated!
    assert res.status_code == 200
    assert res.json()["answer"] == "Answer during generation quota lockout."


def test_ask_ai_retrieved_chunks_used_instead_of_full_transcript(ask_ai_setup):
    """Verify relevant NoteEmbedding chunks are retrieved and passed into prompt instead of entire text."""
    client = ask_ai_setup["client"]
    session = ask_ai_setup["session"]
    lec_broadcast = ask_ai_setup["lecture_broadcast"]
    headers = ask_ai_setup["headers_enrolled"]

    # Seed 2 distinct NoteEmbedding chunks
    from app.models.note_embedding import NoteEmbedding
    chunk1 = NoteEmbedding(
        lecture_id=lec_broadcast.id,
        subject_id=lec_broadcast.subject_id,
        chunk_text="CHUNK_A_ROUND_ROBIN: Round robin allocates CPU time slices in a circular queue.",
        embedding=[0.9] * 384,
    )
    chunk2 = NoteEmbedding(
        lecture_id=lec_broadcast.id,
        subject_id=lec_broadcast.subject_id,
        chunk_text="CHUNK_B_PAGE_REPLACEMENT: LRU replaces the page that has not been used for the longest period.",
        embedding=[-0.9] * 384,
    )
    session.add_all([chunk1, chunk2])
    session.commit()

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Answer from chunk A."}))

    # Mock query embedding so it matches chunk 1 highly
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[0.9] * 384):
        with patch("app.services.generation_service.call_groq_llm", mock_llm):
            res = client.post(
                f"/lectures/{lec_broadcast.id}/ask-ai",
                json={"question": "Tell me about circular queues in round robin"},
                headers=headers,
            )

    assert res.status_code == 200
    mock_llm.assert_called_once()
    prompt_used = mock_llm.call_args[0][0]
    assert "CHUNK_A_ROUND_ROBIN" in prompt_used
    assert "CHUNK_B_PAGE_REPLACEMENT" not in prompt_used


def test_ask_ai_no_relevant_context_returns_clear_response(ask_ai_setup):
    """Verify Ask AI returns a clear message when no lecture context is relevant and avoids calling LLM."""
    client = ask_ai_setup["client"]
    session = ask_ai_setup["session"]
    lec_broadcast = ask_ai_setup["lecture_broadcast"]
    headers = ask_ai_setup["headers_enrolled"]

    # Seed NoteEmbedding chunks that have zero similarity
    from app.models.note_embedding import NoteEmbedding
    chunk1 = NoteEmbedding(
        lecture_id=lec_broadcast.id,
        subject_id=lec_broadcast.subject_id,
        chunk_text="B-Tree indices in database systems.",
        embedding=[0.1] * 384,
    )
    session.add(chunk1)
    session.commit()

    mock_llm = MagicMock()

    # Query embedding is completely orthogonal / negative similarity
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[-0.9] * 384):
        with patch("app.services.generation_service.call_groq_llm", mock_llm):
            res = client.post(
                f"/lectures/{lec_broadcast.id}/ask-ai",
                json={"question": "What is photosynthesis in biology?"},
                headers=headers,
            )

    assert res.status_code == 200
    data = res.json()
    assert "does not contain enough relevant information" in data["answer"]
    # LLM was never called, saving tokens!
    mock_llm.assert_not_called()


def test_ask_ai_daily_question_limit_enforced_and_response_headers(ask_ai_setup, monkeypatch):
    """Verify daily question limit per student is enforced and returns HTTP 429 once reached."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    from app.services.generation_service import default_student_limiter
    default_student_limiter.reset()

    # Set limit to 2 questions
    monkeypatch.setattr(settings, "ASK_AI_DAILY_STUDENT_LIMIT", 2)

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Valid answer."}))

    with patch("app.services.generation_service.call_groq_llm", mock_llm):
        # Request 1: Success (1 used, 1 remaining)
        res1 = client.post(f"/lectures/{lec_id}/ask-ai", json={"question": "Q1"}, headers=headers)
        assert res1.status_code == 200
        assert res1.json()["remaining_questions"] == 1
        assert res1.json()["daily_limit"] == 2

        # Request 2: Success (2 used, 0 remaining)
        res2 = client.post(f"/lectures/{lec_id}/ask-ai", json={"question": "Q2"}, headers=headers)
        assert res2.status_code == 200
        assert res2.json()["remaining_questions"] == 0
        assert res2.json()["daily_limit"] == 2

        # Request 3: Limit reached -> HTTP 429
        res3 = client.post(f"/lectures/{lec_id}/ask-ai", json={"question": "Q3"}, headers=headers)
        assert res3.status_code == 429
        detail = res3.json()["detail"]
        assert "Daily question limit of 2 questions reached" in detail
        assert "00:00 UTC" in detail


def test_ask_ai_student_quota_isolation(ask_ai_setup, monkeypatch):
    """Verify student A exhausting their question limit does not block student B."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers_a = ask_ai_setup["headers_enrolled"]
    stu_b = ask_ai_setup["student_not_enrolled"]
    session = ask_ai_setup["session"]

    # Enroll student B so they have legitimate access
    from app.models.enrollment import Enrollment
    session.add(Enrollment(batch_id=ask_ai_setup["lecture_broadcast"].batch_id, student_id=stu_b.id))
    session.commit()

    token_b = security.create_access_token({"sub": str(stu_b.id), "username": "charles", "role": "student"})
    headers_b = {"Authorization": f"Bearer {token_b}"}

    from app.services.generation_service import default_student_limiter
    default_student_limiter.reset()

    # Limit of 1 question
    monkeypatch.setattr(settings, "ASK_AI_DAILY_STUDENT_LIMIT", 1)

    mock_llm = MagicMock(return_value=json.dumps({"answer": "Answer"}))

    with patch("app.services.generation_service.call_groq_llm", mock_llm):
        # Student A uses their 1 question
        res_a1 = client.post(f"/lectures/{lec_id}/ask-ai", json={"question": "QA1"}, headers=headers_a)
        assert res_a1.status_code == 200

        # Student A is now blocked
        res_a2 = client.post(f"/lectures/{lec_id}/ask-ai", json={"question": "QA2"}, headers=headers_a)
        assert res_a2.status_code == 429

        # Student B asks their question -> SUCCEEDS!
        res_b1 = client.post(f"/lectures/{lec_id}/ask-ai", json={"question": "QB1"}, headers=headers_b)
        assert res_b1.status_code == 200
        assert res_b1.json()["remaining_questions"] == 0


def test_ask_ai_daily_reset_behavior():
    """Verify question limiter resets when UTC day rolls over."""
    from datetime import datetime, timezone
    from app.services.generation_service import StudentDailyQuestionLimiter
    limiter = StudentDailyQuestionLimiter(default_limit=2)

    day1 = datetime(2026, 11, 4, 10, 0, 0, tzinfo=timezone.utc)
    day2 = datetime(2026, 11, 5, 0, 1, 0, tzinfo=timezone.utc)

    # Exhaust day 1
    limiter.check_and_increment(student_id=101, limit=2, now_utc=day1)
    limiter.check_and_increment(student_id=101, limit=2, now_utc=day1)

    # Reached limit on day 1
    used, remaining, limit = limiter.get_usage(student_id=101, limit=2, now_utc=day1)
    assert used == 2
    assert remaining == 0

    # On day 2, counter has reset to 0
    used_day2, remaining_day2, limit_day2 = limiter.get_usage(student_id=101, limit=2, now_utc=day2)
    assert used_day2 == 0
    assert remaining_day2 == 2


def test_ask_ai_quota_get_endpoint(ask_ai_setup):
    """Verify GET /lectures/{lecture_id}/ask-ai/quota returns student's current usage status."""
    client = ask_ai_setup["client"]
    lec_id = ask_ai_setup["lecture_broadcast"].id
    headers = ask_ai_setup["headers_enrolled"]

    res = client.get(f"/lectures/{lec_id}/ask-ai/quota", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "remaining_questions" in data
    assert "daily_limit" in data
    assert "used_today" in data
    assert data["resets_at"] == "00:00 UTC"
