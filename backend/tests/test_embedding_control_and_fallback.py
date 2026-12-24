"""Unit 7: Embedding Generation Control & Keyword Retrieval Fallback Tests.

Tests verify:
1. Configuration toggle default (ENABLE_NOTE_EMBEDDINGS = False) and environment overrides.
2. Skipping embedding model load, calculation, and persistence during lecture generation when disabled.
3. Pure keyword-overlap retrieval fallback in Ask AI without invoking embedding_service when disabled.
4. Correct relevance ranking, irrelevant query rejection, and character budget enforcement under keyword retrieval.
5. Preservation of existing NoteEmbedding records and database schema integrity.
6. Execution of full embedding workflow when ENABLE_NOTE_EMBEDDINGS is toggled to True.
"""

import os
from unittest.mock import MagicMock, patch
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, settings
from app.db.base import Base
from app.models.faculty import Faculty
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.models.note import Note
from app.models.note_embedding import NoteEmbedding
from app.services import generation_service, search_service
from app.services.generation_service import (
    retrieve_relevant_lecture_chunks,
    ask_ai_about_lecture,
    _keyword_overlap_score,
)


@pytest.fixture
def sqlite_db():
    """In-memory SQLite session with full schema initialized."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = SessionLocal()

    # Seed baseline lecturer, subject, batch, lecture, transcript
    faculty = Faculty(
        name="Prof. Turing",
        email="turing@university.edu",
        username="turing",
        password_hash="mock_hash_32_bytes_long_secret_123",
    )
    session.add(faculty)
    session.commit()

    subject = Subject(
        name="Operating Systems",
        faculty_id=faculty.id,
    )
    session.add(subject)
    session.commit()

    batch = Batch(
        batchname="2026-A",
        subject_id=subject.id,
    )
    session.add(batch)
    session.commit()

    lecture = Lecture(
        subject_id=subject.id,
        batch_id=batch.id,
        faculty_id=faculty.id,
        title="Process Scheduling & Memory Management",
        original_filename="lecture1.mp3",
        file_type="audio/mpeg",
        file_size=2048,
        storage_path="lecture1.mp3",
        status="transcribed",
    )
    session.add(lecture)
    session.commit()

    transcript = Transcript(
        lecture_id=lecture.id,
        raw_text=(
            "Welcome to CS301. Today we discuss process scheduling algorithms including Round Robin "
            "and shortest job first. Round robin assigns each process a fixed time quantum. "
            "Next, we cover virtual memory and paging mechanisms where pages are mapped to frames. "
            "Finally, deadlocks occur when four conditions hold: mutual exclusion, hold and wait, "
            "no preemption, and circular wait."
        ),
        corrected_text=(
            "Welcome to CS301. Today we discuss process scheduling algorithms including Round Robin "
            "and shortest job first. Round robin assigns each process a fixed time quantum. "
            "Next, we cover virtual memory and paging mechanisms where pages are mapped to frames. "
            "Finally, deadlocks occur when four conditions hold: mutual exclusion, hold and wait, "
            "no preemption, and circular wait."
        ),
        status="completed",
    )
    session.add(transcript)
    session.commit()

    try:
        yield {
            "session": session,
            "faculty": faculty,
            "subject": subject,
            "batch": batch,
            "lecture": lecture,
            "transcript": transcript,
        }
    finally:
        session.close()


# ============================================================================
# 1. Configuration & Feature Flag Specification
# ============================================================================

def test_feature_flag_default_is_disabled():
    """Verify that ENABLE_NOTE_EMBEDDINGS defaults to False for pilot safety."""
    test_settings = Settings()
    assert test_settings.ENABLE_NOTE_EMBEDDINGS is False


def test_feature_flag_environment_override(monkeypatch):
    """Verify that ENABLE_NOTE_EMBEDDINGS can be toggled via environment variable."""
    monkeypatch.setenv("ENABLE_NOTE_EMBEDDINGS", "true")
    test_settings = Settings()
    assert test_settings.ENABLE_NOTE_EMBEDDINGS is True

    monkeypatch.setenv("ENABLE_NOTE_EMBEDDINGS", "false")
    test_settings_off = Settings()
    assert test_settings_off.ENABLE_NOTE_EMBEDDINGS is False


# ============================================================================
# 2. Lecture Generation Skips Embeddings When Disabled
# ============================================================================

def test_process_lecture_generation_skips_embeddings_when_disabled(sqlite_db, monkeypatch):
    """When ENABLE_NOTE_EMBEDDINGS is False, process_lecture_generation must:
    1. Successfully generate notes, flashcards, quizzes, glossary, and concept edges.
    2. Completely skip create_note_embeddings_for_lecture.
    3. Persist 0 NoteEmbedding records in the database.
    """
    monkeypatch.setattr(settings, "ENABLE_NOTE_EMBEDDINGS", False)
    session = sqlite_db["session"]
    lecture = sqlite_db["lecture"]

    mock_llm_output = """{
        "notes_markdown": "# Process Scheduling\\n\\nRound Robin uses time slices.",
        "summary_text": "Overview of scheduling and memory.",
        "flashcards": [{"question": "What is Round Robin?", "answer": "Preemptive scheduling algorithm"}],
        "quizzes": [{"question": "Which algorithm uses quantum?", "options": ["FIFO", "Round Robin", "SJF", "Priority"], "correct_answer": "Round Robin", "explanation": "Round Robin uses time slices."}],
        "glossary": [{"term": "Time Quantum", "definition": "Fixed time slice allocated per process"}]
    }"""

    import json
    parsed_json = json.loads(mock_llm_output)
    mock_usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}

    with patch("app.services.generation_service.call_groq_llm_with_fallback", return_value=(mock_llm_output, "openai/gpt-oss-120b", mock_usage, parsed_json)):
        with patch("app.services.search_service.create_note_embeddings_for_lecture") as mock_create_emb:
            updated_lec = generation_service.process_lecture_generation(session, lecture.id)

    # Note embeddings creation must NOT be called
    mock_create_emb.assert_not_called()

    # NoteEmbedding table must contain 0 records for this lecture
    emb_count = session.query(NoteEmbedding).filter(NoteEmbedding.lecture_id == lecture.id).count()
    assert emb_count == 0

    # Lecture notes and draft status must be persisted correctly
    assert updated_lec.status == "draft"
    note_obj = session.query(Note).filter(Note.lecture_id == lecture.id).first()
    assert note_obj is not None
    assert "Round Robin" in note_obj.markdown_content


def test_process_lecture_generation_creates_embeddings_when_enabled(sqlite_db, monkeypatch):
    """When ENABLE_NOTE_EMBEDDINGS is True, process_lecture_generation must call
    create_note_embeddings_for_lecture and persist records.
    """
    monkeypatch.setattr(settings, "ENABLE_NOTE_EMBEDDINGS", True)
    session = sqlite_db["session"]
    lecture = sqlite_db["lecture"]

    mock_llm_output = """{
        "notes_markdown": "# Process Scheduling\\n\\nRound Robin uses time slices.",
        "summary_text": "Overview of scheduling.",
        "flashcards": [{"question": "What is RR?", "answer": "Round robin"}],
        "quizzes": [{"question": "RR?", "options": ["A", "B"], "correct_answer": "A", "explanation": "A"}],
        "glossary": [{"term": "Quantum", "definition": "Time slice"}]
    }"""

    # Mock embedding creation so it records NoteEmbedding entries
    def fake_create_embeddings(db, lec_id, sub_id, chunks):
        records = [
            NoteEmbedding(lecture_id=lec_id, subject_id=sub_id, chunk_text=c, embedding=[0.1] * 384)
            for c in chunks
        ]
        db.add_all(records)
        return records

    import json
    parsed_json = json.loads(mock_llm_output)
    mock_usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}

    with patch("app.services.generation_service.call_groq_llm_with_fallback", return_value=(mock_llm_output, "openai/gpt-oss-120b", mock_usage, parsed_json)):
        with patch("app.services.search_service.create_note_embeddings_for_lecture", side_effect=fake_create_embeddings) as mock_create:
            updated_lec = generation_service.process_lecture_generation(session, lecture.id)

    mock_create.assert_called_once()
    emb_count = session.query(NoteEmbedding).filter(NoteEmbedding.lecture_id == lecture.id).count()
    assert emb_count > 0


# ============================================================================
# 3. Ask AI Keyword Overlap Retrieval Fallback (Zero Embedding Model Calls)
# ============================================================================

def test_ask_ai_retrieval_does_not_invoke_embedding_service_when_disabled(sqlite_db, monkeypatch):
    """Verify that Ask AI retrieval completely bypasses embedding_service when
    ENABLE_NOTE_EMBEDDINGS is False.
    """
    monkeypatch.setattr(settings, "ENABLE_NOTE_EMBEDDINGS", False)
    session = sqlite_db["session"]
    lecture = sqlite_db["lecture"]
    transcript = sqlite_db["transcript"]

    with patch("app.services.embedding_service.generate_query_embedding") as mock_q_emb:
        with patch("app.services.embedding_service.generate_embeddings") as mock_chunk_emb:
            retrieved = retrieve_relevant_lecture_chunks(
                db=session,
                lecture_id=lecture.id,
                question="How does round robin scheduling work with time quantum?",
                transcript=transcript,
            )

    # Embedding service must NEVER be called
    mock_q_emb.assert_not_called()
    mock_chunk_emb.assert_not_called()

    # Keyword retrieval must return the relevant chunk
    assert len(retrieved) >= 1
    assert any("Round Robin" in chunk or "quantum" in chunk for chunk in retrieved)


def test_keyword_retrieval_ranks_by_keyword_density():
    """Verify that keyword overlap retrieval ranks chunks with higher keyword overlap higher."""
    chunks = [
        "Chunk 1: Deadlocks occur when mutual exclusion, hold and wait, and circular wait happen.",
        "Chunk 2: Round Robin scheduling uses a time quantum to cycle through active ready processes.",
        "Chunk 3: Virtual memory uses page tables to translate virtual pages into physical page frames.",
    ]
    query = "round robin time quantum process scheduling"

    results = _keyword_overlap_score(query, chunks, min_overlap_ratio=0.20)
    assert len(results) >= 1
    # Chunk 2 has highest density of query terms
    assert "Round Robin" in results[0]
    assert "time quantum" in results[0]


def test_keyword_retrieval_rejects_irrelevant_query():
    """Verify that questions with zero relevance to the lecture content return empty list."""
    chunks = [
        "Operating system kernel architecture and process control blocks.",
        "Virtual memory management and demand paging.",
    ]
    query = "What is the capital city of Peru?"

    results = _keyword_overlap_score(query, chunks, min_overlap_ratio=0.20)
    assert results == []


def test_ask_ai_about_lecture_returns_no_context_message_without_llm(sqlite_db, monkeypatch):
    """Verify that an irrelevant question causes ask_ai_about_lecture to return the clear
    no-context message without making any Groq LLM API calls.
    """
    monkeypatch.setattr(settings, "ENABLE_NOTE_EMBEDDINGS", False)
    transcript = sqlite_db["transcript"]

    with patch("app.services.embedding_service.generate_query_embedding") as mock_q_emb:
        with patch("app.services.generation_service.call_groq_llm") as mock_llm:
            answer = ask_ai_about_lecture(
                transcript=transcript,
                question="What is the currency of Japan?",
            )

    mock_q_emb.assert_not_called()
    mock_llm.assert_not_called()
    assert "does not contain enough relevant information" in answer


def test_keyword_retrieval_enforces_context_character_budget():
    """Verify that retrieved context strictly respects max_context_chars and max_chunks."""
    long_chunks = [
        f"Chunk {i}: Process scheduling details and time quantum explanation " + ("x" * 400)
        for i in range(5)
    ]
    query = "process scheduling time quantum"

    # Pass source_text constructed from these chunks
    source_text = "\n\n".join(long_chunks)
    retrieved = retrieve_relevant_lecture_chunks(
        question=query,
        source_text=source_text,
        max_chunks=4,
        max_context_chars=900,
        enable_embeddings=False,
    )

    total_chars = sum(len(c) for c in retrieved)
    assert total_chars <= 900
    assert len(retrieved) < 5


# ============================================================================
# 4. Database Schema & Data Preservation
# ============================================================================

def test_existing_note_embeddings_preserved_when_feature_disabled(sqlite_db, monkeypatch):
    """Verify that existing NoteEmbedding records in the database remain intact,
    readable, and are not purged or mutated when ENABLE_NOTE_EMBEDDINGS is False.
    """
    session = sqlite_db["session"]
    lecture = sqlite_db["lecture"]

    # Pre-populate 2 NoteEmbedding records
    rec1 = NoteEmbedding(
        lecture_id=lecture.id,
        subject_id=lecture.subject_id,
        chunk_text="Historical chunk 1: CPU Cache levels L1 and L2.",
        embedding=[0.25] * 384,
    )
    rec2 = NoteEmbedding(
        lecture_id=lecture.id,
        subject_id=lecture.subject_id,
        chunk_text="Historical chunk 2: Direct memory access DMA controllers.",
        embedding=[0.50] * 384,
    )
    session.add_all([rec1, rec2])
    session.commit()

    # Disable embeddings
    monkeypatch.setattr(settings, "ENABLE_NOTE_EMBEDDINGS", False)

    # Retrieval should be able to reuse the chunk text for keyword matching without model calls
    with patch("app.services.embedding_service.generate_query_embedding") as mock_q_emb:
        retrieved = retrieve_relevant_lecture_chunks(
            db=session,
            lecture_id=lecture.id,
            question="What are CPU cache levels L1 and L2?",
        )

    mock_q_emb.assert_not_called()
    assert len(retrieved) == 1
    assert "CPU Cache levels" in retrieved[0]

    # Verify records in NoteEmbedding table remain untouched
    persisted = session.query(NoteEmbedding).filter(NoteEmbedding.lecture_id == lecture.id).all()
    assert len(persisted) == 2
    assert persisted[0].chunk_text == "Historical chunk 1: CPU Cache levels L1 and L2."
    assert persisted[1].chunk_text == "Historical chunk 2: Direct memory access DMA controllers."
