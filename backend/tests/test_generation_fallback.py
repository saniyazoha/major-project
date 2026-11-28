"""Unit 3 test suite: LLM Model Fallback, Per-Model Quota Tracking,
Circuit Breakers, and Usage Tracking with Groq OpenAI-compatible model IDs.
"""

import json
import time
from typing import Dict, Any, List
from unittest.mock import MagicMock, patch
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.faculty import Faculty
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.models.note import Note
from app.models.flashcard import Flashcard
from app.models.quiz import Quiz
from app.models.glossary import Glossary

from app.services import generation_service
from app.services.generation_service import (
    GenerationError,
    GenerationParseError,
    NonRetryableGenerationError,
    DailyQuotaExceededError,
    RateLimitExceededError,
    GroqJsonValidationError,
    ModelCircuitBreaker,
    CircuitState,
    LectureUsageTracker,
    GroqConcurrencyCoordinator,
    call_groq_llm,
    call_groq_llm_with_fallback,
    process_lecture_generation,
    extract_usage,
    default_circuit_breaker,
    default_groq_coordinator,
    default_usage_tracker,
)
from app.core.config import settings


class MockHttpxResponse:
    def __init__(self, status_code: int = 429, headers: dict = None):
        self.status_code = status_code
        self.headers = headers or {}


class MockAPIStatusError(Exception):
    def __init__(self, message: str, status_code: int, headers: dict = None, body: dict = None):
        super().__init__(message)
        self.status_code = status_code
        self.response = MockHttpxResponse(status_code, headers)
        self.body = body or {}


@pytest.fixture
def fallback_db():
    """In-memory SQLite database seeded for fallback testing."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    fac = Faculty(name="Dr. Fallback", username="drfallback", password_hash="hash123")
    session.add(fac)
    session.commit()

    sub = Subject(name="Fault Tolerant Systems", faculty_id=fac.id)
    session.add(sub)
    session.commit()

    batch = Batch(subject_id=sub.id, batchname="Section-FT")
    session.add(batch)
    session.commit()

    lec = Lecture(
        title="Resilient Architectures",
        subject_id=sub.id,
        batch_id=batch.id,
        faculty_id=fac.id,
        original_filename="resilience.mp3",
        file_type="audio/mpeg",
        file_size=2048,
        storage_path="lectures/resilience.mp3",
        status="uploaded",
        generation_error_message=None,
    )
    session.add(lec)
    session.commit()

    yield {"session": session, "lecture": lec, "faculty": fac, "subject": sub}

    session.close()
    Base.metadata.drop_all(bind=engine)


def make_valid_study_pack(notes_title: str = "Test Notes") -> str:
    """Helper to return valid study pack JSON adhering to Unit 2 summary-free schema."""
    return json.dumps({
        "notes_markdown": f"# {notes_title}\nDetailed educational notes.",
        "flashcards": [{"question": "Q1", "answer": "A1"}],
        "quizzes": [{
            "question": "Quiz 1?",
            "options": ["A", "B", "C", "D"],
            "correct_answer": "A",
            "explanation": "Exp 1"
        }],
        "glossary": [{"term": "Consensus", "definition": "Agreement mechanism"}]
    })


# ============================================================================
# 1. Fallback Order & Escalation Tests
# ============================================================================

def test_primary_model_succeeds():
    """Verify that when primary model succeeds, it generates content and fallback is not invoked."""
    cb = ModelCircuitBreaker()
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    called_models = []

    def mock_caller(prompt, **kwargs):
        model = kwargs.get("model")
        called_models.append(model)
        usage = {"model": model, "prompt_tokens": 150, "completion_tokens": 300, "total_tokens": 450}
        return make_valid_study_pack("Primary Success"), usage

    content, model_used, usage, parsed = call_groq_llm_with_fallback(
        prompt="Generate pack",
        models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
        llm_caller=mock_caller,
        circuit_breaker=cb,
        coordinator=coord,
    )

    assert model_used == "openai/gpt-oss-120b"
    assert called_models == ["openai/gpt-oss-120b"]
    assert usage["total_tokens"] == 450
    assert cb.is_available("openai/gpt-oss-120b") is True


def test_primary_quota_exhaustion_triggers_second_model():
    """Verify that 429 daily quota exhaustion on primary model triggers failover to second model."""
    cb = ModelCircuitBreaker()
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    called_models = []

    def mock_caller(prompt, **kwargs):
        model = kwargs.get("model")
        called_models.append(model)
        if model == "openai/gpt-oss-120b":
            raise DailyQuotaExceededError(
                "AI provider daily token quota (TPD) is currently exhausted.",
                retry_delay_seconds=3600.0,
                metric="TPD",
            )
        usage = {"model": model, "prompt_tokens": 80, "completion_tokens": 120, "total_tokens": 200}
        return make_valid_study_pack("Second Model Success"), usage

    content, model_used, usage, parsed = call_groq_llm_with_fallback(
        prompt="Generate pack",
        models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
        llm_caller=mock_caller,
        circuit_breaker=cb,
        coordinator=coord,
    )

    assert model_used == "openai/gpt-oss-20b"
    assert called_models == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert usage["total_tokens"] == 200

    # Primary model is in cooldown, second model is available
    assert cb.is_available("openai/gpt-oss-120b") is False
    assert cb.is_available("openai/gpt-oss-20b") is True


def test_unsupported_model_quarantined_and_fails_over():
    """Verify that encountering an unsupported model (HTTP 404 / NotFound)
    immediately quarantines it and fails over without retrying."""
    cb = ModelCircuitBreaker()
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    called_models = []

    def mock_caller(prompt, **kwargs):
        model = kwargs.get("model")
        called_models.append(model)
        if model == "unsupported/model":
            raise MockAPIStatusError("Model 'unsupported/model' not found", status_code=404)
        usage = {"model": model, "prompt_tokens": 50, "completion_tokens": 90, "total_tokens": 140}
        return make_valid_study_pack("Supported Model Success"), usage

    content, model_used, usage, parsed = call_groq_llm_with_fallback(
        prompt="Generate pack",
        models=["unsupported/model", "openai/gpt-oss-20b"],
        llm_caller=mock_caller,
        circuit_breaker=cb,
        coordinator=coord,
    )

    assert model_used == "openai/gpt-oss-20b"
    assert called_models == ["unsupported/model", "openai/gpt-oss-20b"]
    assert usage["total_tokens"] == 140

    # Unsupported model quarantined for 300s, target model available
    assert cb.is_available("unsupported/model") is False
    assert cb.get_remaining_cooldown("unsupported/model") > 200.0
    assert cb.is_available("openai/gpt-oss-20b") is True


def test_all_models_unavailable_produces_clear_failure():
    """Verify that when all models in the fallback chain fail, a clear GenerationError is raised."""
    cb = ModelCircuitBreaker()
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    def mock_caller(prompt, **kwargs):
        model = kwargs.get("model")
        raise MockAPIStatusError(f"Provider error on {model}", status_code=500)

    with pytest.raises(GenerationError) as exc_info:
        call_groq_llm_with_fallback(
            prompt="Generate pack",
            models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
            max_retries_per_model=1,
            llm_caller=mock_caller,
            circuit_breaker=cb,
            coordinator=coord,
        )

    err_msg = str(exc_info.value)
    assert "All candidate LLM models in fallback chain" in err_msg
    assert "openai/gpt-oss-120b" in err_msg
    assert "openai/gpt-oss-20b" in err_msg


def test_invalid_json_triggers_immediate_escalation():
    """Verify that when candidate model outputs malformed JSON, escalation occurs immediately to next model."""
    cb = ModelCircuitBreaker()
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    called_models = []

    def mock_caller(prompt, **kwargs):
        model = kwargs.get("model")
        called_models.append(model)
        if model == "openai/gpt-oss-120b":
            return "This is not JSON at all! Just conversational chatter."
        return make_valid_study_pack("Model 2 Good JSON")

    content, model_used, usage, parsed = call_groq_llm_with_fallback(
        prompt="Generate pack",
        models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
        max_retries_per_model=1,
        validate_fn=generation_service.parse_and_validate_generation_json,
        llm_caller=mock_caller,
        circuit_breaker=cb,
        coordinator=coord,
    )

    assert model_used == "openai/gpt-oss-20b"
    assert "Model 2 Good JSON" in content
    assert called_models == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


def test_authentication_error_aborts_immediately():
    """Verify that permanent auth/config errors (401/403) abort immediately without cycling all models."""
    cb = ModelCircuitBreaker()
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    called_models = []

    def mock_caller(prompt, **kwargs):
        model = kwargs.get("model")
        called_models.append(model)
        raise MockAPIStatusError("Invalid API Key provided", status_code=401)

    with pytest.raises(NonRetryableGenerationError) as exc_info:
        call_groq_llm_with_fallback(
            prompt="Generate pack",
            models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
            llm_caller=mock_caller,
            circuit_breaker=cb,
            coordinator=coord,
        )

    # Exactly 1 model was called; did NOT waste time on model 2 with invalid API key
    assert len(called_models) == 1
    assert called_models == ["openai/gpt-oss-120b"]
    assert "Permanent AI provider authentication failure" in str(exc_info.value)


# ============================================================================
# 2. Circuit Breaker & Quota Tracking Tests
# ============================================================================

def test_circuit_breaker_cooldown_behavior():
    """Verify circuit breaker trips after consecutive failures and recovers after cooldown."""
    cb = ModelCircuitBreaker(failure_threshold=2, default_cooldown_seconds=10.0)

    assert cb.is_available("model-x") is True
    assert cb.get_state("model-x") == CircuitState.CLOSED

    # 1 failure: not tripped yet
    tripped = cb.record_failure("model-x", Exception("Server timeout"))
    assert tripped is False
    assert cb.is_available("model-x") is True
    assert cb.get_state("model-x") == CircuitState.CLOSED

    # 2nd failure: trips breaker
    tripped = cb.record_failure("model-x", Exception("Server timeout"))
    assert tripped is True
    assert cb.is_available("model-x") is False
    assert cb.get_state("model-x") == CircuitState.OPEN
    assert cb.get_remaining_cooldown("model-x") > 0.0

    # Model in cooldown is skipped by fallback
    called_models = []
    def mock_caller(prompt, **kwargs):
        m = kwargs.get("model")
        called_models.append(m)
        return make_valid_study_pack("Fallback Success")

    content, model_used, usage, parsed = call_groq_llm_with_fallback(
        prompt="Generate",
        models=["model-x", "model-y"],
        circuit_breaker=cb,
        llm_caller=mock_caller,
    )

    # model-x was skipped, model-y was used
    assert model_used == "model-y"
    assert called_models == ["model-y"]

    # Simulating cooldown expiration and recovery
    cb.reset("model-x")
    assert cb.is_available("model-x") is True
    assert cb.get_state("model-x") == CircuitState.CLOSED


def test_circuit_breaker_half_open_probe_behavior():
    """Verify HALF_OPEN circuit state permits exactly one canary probe and recovers on success."""
    cb = ModelCircuitBreaker(failure_threshold=2, default_cooldown_seconds=0.01)

    # Trip breaker
    cb.record_failure("test-probe-model", Exception("Fail 1"))
    cb.record_failure("test-probe-model", Exception("Fail 2"))
    assert cb.get_state("test-probe-model") == CircuitState.OPEN

    # Wait for cooldown to expire
    time.sleep(0.02)

    # Now state is HALF_OPEN
    assert cb.get_state("test-probe-model") == CircuitState.HALF_OPEN

    # First probe request is allowed and claims the probe
    assert cb.is_available("test-probe-model") is True

    # Concurrent request while probe is in flight is rejected
    assert cb.is_available("test-probe-model") is False

    # Once probe succeeds, state transitions to CLOSED
    cb.record_success("test-probe-model")
    assert cb.get_state("test-probe-model") == CircuitState.CLOSED
    assert cb.is_available("test-probe-model") is True


def test_per_model_quota_isolation():
    """Verify that quota exhaustion for model A does NOT disable or block model B."""
    coord = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    cb = ModelCircuitBreaker()

    # Exhaust model-a daily quota
    coord.record_daily_quota_exhaustion(delay_seconds=3600.0, model="model-a")
    cb.record_rate_limit("model-a", delay_seconds=3600.0, is_daily=True)

    # model-a is exhausted
    assert cb.is_available("model-a") is False
    with pytest.raises(DailyQuotaExceededError):
        coord.check_daily_quota(model="model-a")

    # model-b is completely healthy and isolated
    assert cb.is_available("model-b") is True
    coord.check_daily_quota(model="model-b")  # Does not raise!

    # Model b can acquire execution slot without blocking
    with coord.slot(model="model-b"):
        pass  # Successful acquisition


# ============================================================================
# 3. Token Usage Recording & Missing Metadata Tests
# ============================================================================

def test_token_usage_recording_and_missing_metadata():
    """Verify that complete token usage is accurately recorded and missing metadata is safely handled."""
    tracker = LectureUsageTracker()

    # Segment 1: complete usage
    tracker.record_call_usage(
        lecture_id=42,
        model="openai/gpt-oss-120b",
        usage_dict={"prompt_tokens": 120, "completion_tokens": 250, "total_tokens": 370},
        segment_index=0,
    )

    # Segment 2: missing token usage (None fields)
    tracker.record_call_usage(
        lecture_id=42,
        model="openai/gpt-oss-120b",
        usage_dict=None,
        segment_index=1,
    )

    usage = tracker.get_lecture_usage(lecture_id=42)
    assert usage is not None
    assert usage["lecture_id"] == 42
    assert usage["model_used"] == "openai/gpt-oss-120b"
    assert usage["calls_count"] == 2
    assert usage["prompt_tokens"] == 120
    assert usage["completion_tokens"] == 250
    assert usage["total_tokens"] == 370

    # Call with completely missing usage for a new lecture
    tracker.record_call_usage(
        lecture_id=99,
        model="openai/gpt-oss-20b",
        usage_dict={"prompt_tokens": None, "completion_tokens": None, "total_tokens": None},
        segment_index=0,
    )

    usage_empty = tracker.get_lecture_usage(lecture_id=99)
    assert usage_empty is not None
    assert usage_empty["prompt_tokens"] is None
    assert usage_empty["completion_tokens"] is None
    assert usage_empty["total_tokens"] is None


def test_extract_usage_safety():
    """Verify extract_usage extracts attributes or dict keys safely from diverse mock structures."""
    # From object with attributes
    class MockUsage:
        prompt_tokens = 10
        completion_tokens = 20
        total_tokens = 30

    class MockResponse:
        model = "custom-groq-model"
        usage = MockUsage()

    u1 = extract_usage(MockResponse(), "default-model")
    assert u1["model"] == "custom-groq-model"
    assert u1["total_tokens"] == 30

    # From None
    u2 = extract_usage(None, "default-model")
    assert u2["model"] == "default-model"
    assert u2["prompt_tokens"] is None

    # From empty dict
    u3 = extract_usage({}, "default-model")
    assert u3["model"] == "default-model"
    assert u3["prompt_tokens"] is None


# ============================================================================
# 4. End-to-End Orchestration & Summary-Free Contract Compatibility Tests
# ============================================================================

def test_full_orchestration_with_fallback_and_summary_free(fallback_db, monkeypatch):
    """Verify process_lecture_generation succeeds with model fallback, records model & usage,
    and preserves Unit 2 summary-free contract (summary_text="")."""
    session = fallback_db["session"]
    lec = fallback_db["lecture"]

    t = Transcript(
        lecture_id=lec.id,
        raw_text="Byzantine fault tolerance and state machine replication in distributed databases.",
        corrected_text="Byzantine fault tolerance and state machine replication in distributed databases.",
        status="completed",
    )
    session.add(t)
    session.commit()

    called_models = []

    def mock_llm_with_fallback(prompt: str, **kwargs) -> tuple:
        target_model = kwargs.get("model", settings.GROQ_LLM_MODEL)
        called_models.append(target_model)
        # Primary fails with TPD
        if target_model == "openai/gpt-oss-120b":
            raise DailyQuotaExceededError("TPD exceeded", retry_delay_seconds=3600.0)
        # Secondary succeeds
        pack = make_valid_study_pack("Resilient Notes")
        usage = {"prompt_tokens": 150, "completion_tokens": 200, "total_tokens": 350, "model": target_model}
        return pack, usage

    monkeypatch.setattr(generation_service, "call_groq_llm", mock_llm_with_fallback)

    updated_lec = process_lecture_generation(session, lec.id, max_retries=2, backoff_seconds=0.0)

    # 1. Lecture status and metadata
    assert updated_lec.status == "draft"
    assert updated_lec.generation_error_message is None
    assert updated_lec.model_used == "openai/gpt-oss-20b"

    # 2. Token usage persisted in memory tracker
    usage_info = default_usage_tracker.get_lecture_usage(lec.id)
    assert usage_info is not None
    assert usage_info["model_used"] == "openai/gpt-oss-20b"
    assert usage_info["total_tokens"] >= 350

    # 3. Unit 2 summary removal verification
    note = session.query(Note).filter(Note.lecture_id == lec.id).first()
    assert note is not None
    assert "Resilient Notes" in note.markdown_content
    assert note.summary_text == ""  # Strictly empty string, NOT NULL compliant

    # 4. Flashcards, Quizzes, Glossary persisted
    assert len(session.query(Flashcard).filter(Flashcard.lecture_id == lec.id).all()) >= 1
    assert len(session.query(Quiz).filter(Quiz.lecture_id == lec.id).all()) >= 1
    assert len(session.query(Glossary).filter(Glossary.lecture_id == lec.id).all()) >= 1
