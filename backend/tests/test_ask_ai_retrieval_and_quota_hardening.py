"""Comprehensive hardening tests for Ask AI quota durability, concurrency safety,
and retrieval fallback quality.
"""

import json
import pytest
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.core.config import settings
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.models.note_embedding import NoteEmbedding
from app.services import generation_service
from app.services.generation_service import (
    StudentDailyQuestionLimiter,
    QuestionLimitExceededError,
    retrieve_relevant_lecture_chunks,
    ask_ai_about_lecture,
    chunk_transcript_text,
)


@pytest.fixture(autouse=True)
def enable_embeddings_for_hardening_tests(monkeypatch):
    """Enable embeddings for Unit 4 hardening tests that explicitly mock embedding_service."""
    monkeypatch.setattr(settings, "ENABLE_NOTE_EMBEDDINGS", True)


@pytest.fixture
def sqlite_session():
    """In-memory SQLite session for testing database isolation and queries."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


# ============================================================================
# 1. Investigate persistent daily limits & in-memory restart lifecycle
# ============================================================================

def test_persistent_daily_limit_investigation_and_restart_behavior():
    """Verify that in-memory limiter maintains state during execution,
    resets on new instance (process restart), and confirm no existing database
    table can safely store student daily Ask AI counts without migrations.
    """
    limiter = StudentDailyQuestionLimiter(default_limit=10)
    utc_now = datetime(2026, 11, 13, 12, 0, 0, tzinfo=timezone.utc)

    # Within the same process instance, state persists
    limiter.check_and_increment(student_id=50, limit=10, now_utc=utc_now)
    limiter.check_and_increment(student_id=50, limit=10, now_utc=utc_now)
    used, remaining, limit = limiter.get_usage(student_id=50, limit=10, now_utc=utc_now)
    assert used == 2
    assert remaining == 8

    # Simulating a process restart (new limiter instance)
    restarted_limiter = StudentDailyQuestionLimiter(default_limit=10)
    r_used, r_remaining, r_limit = restarted_limiter.get_usage(student_id=50, limit=10, now_utc=utc_now)
    assert r_used == 0
    assert r_remaining == 10  # Resets on restart

    # Inspect schema of existing tables to prove no table safely supports atomic student daily counters
    student_cols = {c.name for c in Base.metadata.tables["students"].columns}
    assert "daily_ask_ai_count" not in student_cols
    assert "ask_ai_usage" not in student_cols
    # students table only has identity/auth fields: id, name, rollno, username, email, password_hash
    assert student_cols == {"id", "name", "rollno", "username", "email", "password_hash"}

    # doubts table is strictly for faculty communication
    doubt_cols = {c.name for c in Base.metadata.tables["doubts"].columns}
    assert "status" in doubt_cols  # pending / answered by faculty
    assert "answered_by" in doubt_cols  # FK to faculty

    # lecture_analytics is per-lecture, not per-student
    analytics_cols = {c.name for c in Base.metadata.tables["lecture_analytics"].columns}
    assert "student_id" not in analytics_cols


# ============================================================================
# 2. Concurrency tests at question limit
# ============================================================================

def test_concurrent_requests_at_limit():
    """Verify that under high concurrent load, the limiter is strictly atomic:
    exactly N requests succeed, and all excess requests raise QuestionLimitExceededError
    with zero race conditions or overages.
    """
    limiter = StudentDailyQuestionLimiter(default_limit=5)
    utc_now = datetime(2026, 11, 13, 14, 0, 0, tzinfo=timezone.utc)
    student_id = 77
    limit = 5
    concurrency = 25

    success_count = 0
    exceeded_count = 0

    def worker():
        try:
            limiter.check_and_increment(student_id=student_id, limit=limit, now_utc=utc_now)
            return True
        except QuestionLimitExceededError:
            return False

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = [executor.submit(worker) for _ in range(concurrency)]
        for f in as_completed(futures):
            if f.result():
                success_count += 1
            else:
                exceeded_count += 1

    assert success_count == 5
    assert exceeded_count == 20
    used, remaining, eff_limit = limiter.get_usage(student_id=student_id, limit=limit, now_utc=utc_now)
    assert used == 5
    assert remaining == 0


def test_concurrent_student_isolation():
    """Verify concurrent requests for multiple students remain completely isolated."""
    limiter = StudentDailyQuestionLimiter(default_limit=3)
    utc_now = datetime(2026, 11, 13, 14, 0, 0, tzinfo=timezone.utc)

    # Student 1 consumes all 3
    for _ in range(3):
        limiter.check_and_increment(student_id=1, limit=3, now_utc=utc_now)

    # Student 1 is now blocked
    with pytest.raises(QuestionLimitExceededError):
        limiter.check_and_increment(student_id=1, limit=3, now_utc=utc_now)

    # Student 2 is completely unblocked and can make calls
    u2, r2, _ = limiter.check_and_increment(student_id=2, limit=3, now_utc=utc_now)
    assert u2 == 1
    assert r2 == 2


# ============================================================================
# 3. UTC Midnight Reset Boundary
# ============================================================================

def test_utc_midnight_reset_boundary():
    """Verify that question counters reset cleanly at 00:00:00 UTC boundary."""
    limiter = StudentDailyQuestionLimiter(default_limit=2)

    t_before_midnight = datetime(2026, 11, 13, 23, 59, 59, tzinfo=timezone.utc)
    t_exact_midnight = datetime(2026, 11, 14, 0, 0, 0, tzinfo=timezone.utc)
    t_after_midnight = datetime(2026, 11, 14, 0, 0, 1, tzinfo=timezone.utc)

    # Exhaust limit on Day 1
    limiter.check_and_increment(student_id=99, limit=2, now_utc=t_before_midnight)
    limiter.check_and_increment(student_id=99, limit=2, now_utc=t_before_midnight)

    # Limit reached on Day 1
    with pytest.raises(QuestionLimitExceededError):
        limiter.check_and_increment(student_id=99, limit=2, now_utc=t_before_midnight)

    # Exactly at midnight UTC (Day 2 begins), usage resets
    used_mid, rem_mid, _ = limiter.get_usage(student_id=99, limit=2, now_utc=t_exact_midnight)
    assert used_mid == 0
    assert rem_mid == 2

    # Can successfully increment on Day 2
    u_day2, r_day2, _ = limiter.check_and_increment(student_id=99, limit=2, now_utc=t_after_midnight)
    assert u_day2 == 1
    assert r_day2 == 1


# ============================================================================
# 4. Retrieval Fallback: Relevance Ranking (Not Document Order)
# ============================================================================

def test_retrieval_fallback_relevance_ranking():
    """Verify that fallback chunks are ranked strictly by relevance score descending,
    not arbitrary document or insertion order.
    """
    chunk_a = "Overview of computer architecture and assembly instructions."
    chunk_b = "Memory management covering paging, segmentation, and virtual addresses."
    chunk_c = "CPU scheduling algorithms focusing on round robin and time quantum."

    full_transcript = f"{chunk_a}\n\n{chunk_b}\n\n{chunk_c}"
    query = "How does round robin time quantum scheduling work?"

    # Mock embeddings so chunk_c has highest similarity (0.85), chunk_b has medium (0.35), chunk_a has low (0.10)
    mock_query_vec = [1.0, 0.0, 0.0]

    def mock_emb(texts):
        res = []
        for t in texts:
            if "round robin" in t:
                res.append([0.85, 0.1, 0.0])  # Cosine similarity ~ 0.85
            elif "paging" in t:
                res.append([0.35, 0.5, 0.0])  # Cosine similarity ~ 0.35
            else:
                res.append([0.10, 0.9, 0.0])  # Cosine similarity ~ 0.10
        return res

    with patch("app.services.embedding_service.generate_query_embedding", return_value=mock_query_vec):
        with patch("app.services.embedding_service.generate_embeddings", side_effect=mock_emb):
            retrieved = retrieve_relevant_lecture_chunks(
                question=query,
                source_text=full_transcript,
                min_similarity=0.20,
                max_chunks=3,
            )

    # Chunk C must be ranked FIRST, Chunk B SECOND. Chunk A must be excluded (< 0.20)
    assert len(retrieved) == 2
    assert "round robin" in retrieved[0]
    assert "paging" in retrieved[1]
    assert "assembly" not in "".join(retrieved)


# ============================================================================
# 5. Rejection of Irrelevant Context
# ============================================================================

def test_retrieval_rejection_of_irrelevant_context():
    """Verify that irrelevant questions produce [] and trigger the clear no-context message
    without calling the LLM.
    """
    transcript_text = "Operating system kernel architecture and process control blocks."
    irrelevant_query = "What is the capital of Peru?"

    # Mock embeddings returning low similarity (0.05 < 0.20)
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[1.0, 0.0]):
        with patch("app.services.embedding_service.generate_embeddings", return_value=[[0.05, 0.99]]):
            chunks = retrieve_relevant_lecture_chunks(
                question=irrelevant_query,
                source_text=transcript_text,
                min_similarity=0.20,
            )

    assert chunks == []

    # Verify ask_ai_about_lecture returns no-context message without invoking LLM
    mock_transcript = MagicMock()
    mock_transcript.corrected_text = transcript_text
    mock_transcript.raw_text = transcript_text
    mock_transcript.lecture_id = 1

    mock_llm = MagicMock()
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[1.0, 0.0]):
        with patch("app.services.embedding_service.generate_embeddings", return_value=[[0.05, 0.99]]):
            with patch("app.services.generation_service.call_groq_llm", mock_llm):
                answer = ask_ai_about_lecture(mock_transcript, irrelevant_query)

    assert "does not contain enough relevant information" in answer
    mock_llm.assert_not_called()


# ============================================================================
# 6. Maximum Context-Size Enforcement
# ============================================================================

def test_maximum_context_size_enforcement():
    """Verify that retrieved context cannot exceed max_context_chars regardless of chunk count."""
    # Create 4 large paragraphs of 500 characters each (2000 total)
    paragraphs = [f"Paragraph {i}: " + ("x" * 480) for i in range(4)]
    source_text = "\n\n".join(paragraphs)

    # Mock embeddings so all chunks have high similarity
    mock_emb = [[0.9, 0.0]] * 10
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[1.0, 0.0]):
        with patch("app.services.embedding_service.generate_embeddings", return_value=mock_emb):
            retrieved = retrieve_relevant_lecture_chunks(
                question="Tell me about the paragraphs",
                source_text=source_text,
                min_similarity=0.20,
                max_chunks=5,
                max_context_chars=900,  # Strict character budget
            )

    total_chars = sum(len(c) for c in retrieved)
    assert total_chars <= 900
    assert len(retrieved) < 4  # Cannot fit all 4 chunks


# ============================================================================
# 7. Lecture Isolation Guarantee
# ============================================================================

def test_lecture_isolation_guarantee(sqlite_session):
    """Verify that retrieval strictly isolates lecture content and never exposes
    chunks or embeddings belonging to another lecture.
    """
    # Create Lecture 1 (OS) and Lecture 2 (Math)
    lec1 = Lecture(
        subject_id=1,
        batch_id=1,
        faculty_id=1,
        title="Operating Systems",
        original_filename="os.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="os.mp3",
        status="broadcast",
    )
    lec2 = Lecture(
        subject_id=1,
        batch_id=1,
        faculty_id=1,
        title="Linear Algebra",
        original_filename="math.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="math.mp3",
        status="broadcast",
    )
    sqlite_session.add_all([lec1, lec2])
    sqlite_session.commit()

    # Add NoteEmbedding for Lecture 1 (OS) and Lecture 2 (Math)
    emb_os = NoteEmbedding(
        lecture_id=lec1.id,
        subject_id=1,
        chunk_text="LECTURE_1_CHUNK: Operating system threads and process states.",
        embedding=[0.1, 0.9, 0.0],
    )
    emb_math = NoteEmbedding(
        lecture_id=lec2.id,
        subject_id=1,
        chunk_text="LECTURE_2_CHUNK: Matrix eigenvalues, eigenvectors, and determinants.",
        embedding=[0.9, 0.1, 0.0],
    )
    sqlite_session.add_all([emb_os, emb_math])
    sqlite_session.commit()

    # Query for lecture 1 with a query that matches Lecture 2 (Math) perfectly
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[0.9, 0.1, 0.0]):
        retrieved_for_lec1 = retrieve_relevant_lecture_chunks(
            db=sqlite_session,
            lecture_id=lec1.id,
            question="What are matrix eigenvalues?",
            min_similarity=0.20,
        )

    # Even though Lecture 2 has a 1.0 match, Lecture 1 query MUST NEVER return Lecture 2's chunk!
    for chunk in retrieved_for_lec1:
        assert "LECTURE_2_CHUNK" not in chunk
        assert "eigenvalues" not in chunk

    # Query for lecture 2 specifically
    with patch("app.services.embedding_service.generate_query_embedding", return_value=[0.9, 0.1, 0.0]):
        retrieved_for_lec2 = retrieve_relevant_lecture_chunks(
            db=sqlite_session,
            lecture_id=lec2.id,
            question="What are matrix eigenvalues?",
            min_similarity=0.20,
        )

    assert len(retrieved_for_lec2) == 1
    assert "LECTURE_2_CHUNK" in retrieved_for_lec2[0]


# ============================================================================
# 8. Transcript Chunking Boundary Verification
# ============================================================================

def test_chunk_transcript_text_guarantees():
    """Verify that chunk_transcript_text segments continuous text into bounded chunks,
    respecting max_chunk_chars, sentence boundaries, and empty strings.
    """
    assert chunk_transcript_text("") == []
    assert chunk_transcript_text("   ") == []

    short = "Short single sentence."
    assert chunk_transcript_text(short, max_chunk_chars=100) == [short]

    long_continuous = ". ".join([f"Sentence {i} covers key lecture topics in depth" for i in range(30)]) + "."
    chunks = chunk_transcript_text(long_continuous, max_chunk_chars=400, overlap_chars=50)

    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= 400

