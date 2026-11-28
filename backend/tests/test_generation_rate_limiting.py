import json
import threading
import time
from typing import List
from unittest.mock import MagicMock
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
    RateLimitExceededError,
    DailyQuotaExceededError,
    GroqJsonValidationError,
    RateLimitScope,
    is_non_retryable_error,
    is_rate_limit_error,
    is_json_validation_error,
    parse_retry_delay,
    classify_rate_limit,
    compute_backoff_delay,
    format_duration,
    GroqConcurrencyCoordinator,
    call_groq_llm,
    process_lecture_generation,
)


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
def test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    fac = Faculty(name="Dr. Groq Tester", username="groqtester", password_hash="pass123")
    session.add(fac)
    session.commit()

    sub = Subject(name="Distributed Systems", faculty_id=fac.id)
    session.add(sub)
    session.commit()

    batch = Batch(subject_id=sub.id, batchname="Section-Alpha")
    session.add(batch)
    session.commit()

    lec = Lecture(
        title="Consensus Protocols",
        subject_id=sub.id,
        batch_id=batch.id,
        faculty_id=fac.id,
        original_filename="consensus.mp3",
        file_type="audio/mpeg",
        file_size=2048,
        storage_path="lectures/consensus.mp3",
        status="uploaded",
        generation_error_message=None,
    )
    session.add(lec)
    session.commit()

    yield {"session": session, "lecture": lec, "faculty": fac, "subject": sub}

    session.close()
    Base.metadata.drop_all(bind=engine)


# ============================================================================
# 1. Error Classification & Delay Parsing Tests
# ============================================================================

def test_is_non_retryable_error():
    """Verify permanent errors (auth, bad request, not found) are correctly flagged as non-retryable."""
    assert is_non_retryable_error(NonRetryableGenerationError("Auth failed")) is True

    # Status codes
    assert is_non_retryable_error(MockAPIStatusError("Unauthorized", 401)) is True
    assert is_non_retryable_error(MockAPIStatusError("Forbidden", 403)) is True
    assert is_non_retryable_error(MockAPIStatusError("Not Found", 404)) is True
    assert is_non_retryable_error(MockAPIStatusError("Bad Request", 400)) is True
    assert is_non_retryable_error(MockAPIStatusError("Unprocessable", 422)) is True

    # String patterns
    assert is_non_retryable_error(Exception("Invalid API Key provided")) is True
    assert is_non_retryable_error(Exception("Authentication failed for organization")) is True

    # Retryable / Classified separately: RateLimit, DailyQuota, JsonValidation, ServerError
    assert is_non_retryable_error(MockAPIStatusError("Rate limited", 429)) is False
    assert is_non_retryable_error(MockAPIStatusError("Server error", 500)) is False
    assert is_non_retryable_error(RateLimitExceededError("Exhausted")) is False
    assert is_non_retryable_error(DailyQuotaExceededError("Daily exhausted")) is False
    assert is_non_retryable_error(GroqJsonValidationError("JSON validation error")) is False
    assert is_non_retryable_error(GenerationParseError("JSON invalid")) is False

    # HTTP 400 with json_validate_failed is NOT non-retryable
    json_val_err = MockAPIStatusError(
        "Failed to validate JSON",
        400,
        body={"error": {"code": "json_validate_failed", "message": "Failed to validate JSON"}}
    )
    assert is_non_retryable_error(json_val_err) is False


def test_is_rate_limit_error():
    """Verify HTTP 429 and rate-limiting indicators are correctly classified."""
    assert is_rate_limit_error(RateLimitExceededError("Rate limit hit")) is True
    assert is_rate_limit_error(DailyQuotaExceededError("Daily quota hit")) is True
    assert is_rate_limit_error(MockAPIStatusError("Too Many Requests", 429)) is True
    assert is_rate_limit_error(Exception("Rate limit reached for model openai/gpt-oss-20b")) is True
    assert is_rate_limit_error(Exception("tokens per minute (TPM): Limit 8000, Used 5968")) is True
    assert is_rate_limit_error(Exception("tokens per day (TPD): Limit 200000, Used 199975")) is True
    assert is_rate_limit_error(Exception("Error code: 429 - rate_limit_exceeded")) is True

    # Non-rate-limit errors
    assert is_rate_limit_error(Exception("Database connection timeout")) is False
    assert is_rate_limit_error(MockAPIStatusError("Internal Server Error", 500)) is False


def test_classify_rate_limit_distinguishes_tpd_and_tpm():
    """Verify classify_rate_limit accurately separates TPD (daily) from TPM (transient) limits."""
    # Production TPD error
    tpd_msg = (
        "Rate limit reached for model openai/gpt-oss-20b in organization org_01kq1qhfz9favvd8s56tpwnh5m "
        "on tokens per day (TPD): Limit 200000, Used 199975, Requested 3170. Please try again in 22m38s."
    )
    tpd_err = MockAPIStatusError(tpd_msg, 429, body={"error": {"code": "rate_limit_exceeded", "type": "tokens", "message": tpd_msg}})
    info_tpd = classify_rate_limit(tpd_err)

    assert info_tpd["is_daily"] is True
    assert info_tpd["scope"] == RateLimitScope.DAILY
    assert info_tpd["metric"] == "TPD"
    assert info_tpd["limit"] == 200000
    assert info_tpd["used"] == 199975
    assert info_tpd["requested"] == 3170
    assert info_tpd["retry_delay"] == 1358.0  # 22 * 60 + 38
    assert info_tpd["error_code"] == "rate_limit_exceeded"
    assert info_tpd["error_type"] == "tokens"

    # Production TPM error
    tpm_msg = (
        "Rate limit reached for model openai/gpt-oss-20b in organization org_01kq1qhfz9favvd8s56tpwnh5m "
        "on tokens per minute (TPM): Limit 8000, Used 5968, Requested 3149. Please try again in 8.377499999s."
    )
    tpm_err = MockAPIStatusError(tpm_msg, 429, body={"error": {"code": "rate_limit_exceeded", "type": "tokens", "message": tpm_msg}})
    info_tpm = classify_rate_limit(tpm_err)

    assert info_tpm["is_daily"] is False
    assert info_tpm["scope"] == RateLimitScope.SHORT_TERM
    assert info_tpm["metric"] == "TPM"
    assert info_tpm["limit"] == 8000
    assert info_tpm["used"] == 5968
    assert info_tpm["requested"] == 3149
    assert info_tpm["retry_delay"] == 8.377499999


def test_classify_json_validation_error_separately():
    """Verify HTTP 400 with code json_validate_failed is recognized as a JSON validation error."""
    json_err = MockAPIStatusError(
        "Failed to validate JSON",
        400,
        body={
            "error": {
                "message": "Failed to validate JSON",
                "type": "invalid_request_error",
                "code": "json_validate_failed",
                "failed_generation": "```json\n{\"notes_markdown\": \"test\"}\n```"
            }
        }
    )
    assert is_json_validation_error(json_err) is True
    assert is_non_retryable_error(json_err) is False

    # Standard 400 Bad Request without json_validate_failed
    bad_req_err = MockAPIStatusError(
        "Bad Request: unknown model",
        400,
        body={"error": {"message": "unknown model", "code": "model_not_found"}}
    )
    assert is_json_validation_error(bad_req_err) is False
    assert is_non_retryable_error(bad_req_err) is True


def test_parse_retry_delay_from_headers():
    """Verify retry delay is extracted accurately from standard response headers."""
    err_retry_after = MockAPIStatusError("Rate limited", 429, headers={"retry-after": "6.5"})
    assert parse_retry_delay(err_retry_after) == 6.5

    err_case_insensitive = MockAPIStatusError("Rate limited", 429, headers={"Retry-After": "10"})
    assert parse_retry_delay(err_case_insensitive) == 10.0

    err_tokens = MockAPIStatusError("Rate limited", 429, headers={"x-ratelimit-reset-tokens": "8.37s"})
    assert parse_retry_delay(err_tokens) == 8.37


def test_parse_retry_delay_from_error_messages():
    """Verify regex accurately parses provider error messages matching production Groq formats."""
    # Production Groq error format (TPD)
    prod_msg = (
        "Error code: 429 - {'error': {'message': 'Rate limit reached for model openai/gpt-oss-20b in "
        "organization org_01kq1qhfz9favvd8s56tpwnh5m on tokens per day (TPD): Limit 200000, Used 199975, "
        "Requested 3170. Please try again in 22m38s.', 'type': 'tokens', 'code': 'rate_limit_exceeded'}}"
    )
    assert parse_retry_delay(Exception(prod_msg)) == 1358.0

    # Milliseconds format
    assert parse_retry_delay(Exception("Rate limit exceeded. Please try again in 500ms.")) == 0.5

    # Hours, minutes and seconds
    assert parse_retry_delay(Exception("Limit reached. Please try again in 1h15m20s.")) == 4520.0
    assert parse_retry_delay(Exception("Limit reached. Please try again in 2m.")) == 120.0

    # Natural text format
    assert parse_retry_delay(Exception("Please retry after 10 seconds.")) == 10.0

    # Unparseable format returns None
    assert parse_retry_delay(Exception("Rate limit reached 429 without numeric duration")) is None


def test_format_duration():
    """Verify format_duration converts seconds into human-readable hours, minutes, and seconds."""
    assert format_duration(1358) == "22 minute(s) 38 second(s)"
    assert format_duration(3665) == "1 hour(s) 1 minute(s)"
    assert format_duration(7200) == "2 hour(s)"
    assert format_duration(45) == "45 second(s)"
    assert format_duration(None) == "a short period"


def test_compute_backoff_delay():
    """Verify backoff computation respects provider delay + jitter and exponential backoff fallback."""
    # With provider delay: delay + jitter (0.1 to 0.5s)
    delay_with_provider = compute_backoff_delay(attempt=1, retry_delay=8.0, jitter_factor=0.5)
    assert 8.1 <= delay_with_provider <= 8.5

    # Without provider delay: exponential backoff
    delay_att1 = compute_backoff_delay(attempt=1, retry_delay=None, initial_backoff=2.0, jitter_factor=0.0)
    assert delay_att1 == 2.0  # 2.0 * (2^0)

    delay_att2 = compute_backoff_delay(attempt=2, retry_delay=None, initial_backoff=2.0, jitter_factor=0.0)
    assert delay_att2 == 4.0  # 2.0 * (2^1)

    delay_att3 = compute_backoff_delay(attempt=3, retry_delay=None, initial_backoff=2.0, jitter_factor=0.0)
    assert delay_att3 == 8.0  # 2.0 * (2^2)

    # Capped at max_wait
    delay_capped = compute_backoff_delay(attempt=10, retry_delay=None, initial_backoff=2.0, max_wait=30.0)
    assert delay_capped == 30.0


# ============================================================================
# 2. Daily Quota (TPD) Exhaustion Tests
# ============================================================================

def test_call_groq_llm_tpd_exhaustion_aborts_immediately_without_retrying(monkeypatch):
    """Verify that when a daily quota (TPD) error with 22m wait occurs:
    1. It does NOT cap to 60s and retry prematurely.
    2. It does NOT sleep 22 minutes or block the worker.
    3. It immediately raises DailyQuotaExceededError.
    4. Client is called only ONCE.
    """
    mock_client = MagicMock()
    tpd_msg = (
        "Rate limit reached for model openai/gpt-oss-20b in organization org_01kq1qhfz9favvd8s56tpwnh5m "
        "on tokens per day (TPD): Limit 200000, Used 199975, Requested 3170. Please try again in 22m38s."
    )
    tpd_err = MockAPIStatusError(
        tpd_msg,
        status_code=429,
        body={"error": {"code": "rate_limit_exceeded", "type": "tokens", "message": tpd_msg}},
    )
    mock_client.chat.completions.create.side_effect = tpd_err
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleeper = MagicMock()
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    with pytest.raises(DailyQuotaExceededError) as exc_info:
        call_groq_llm(
            "test prompt",
            max_retries=5,
            sleeper=sleeper,
            coordinator=coordinator,
        )

    # Client was called exactly once — NO repeated retries
    assert mock_client.chat.completions.create.call_count == 1
    # Sleeper was NEVER called — worker thread was not blocked for 22 minutes or 60s
    sleeper.assert_not_called()

    # Exception contains parsed details and human-readable duration
    err = exc_info.value
    assert err.metric == "TPD"
    assert err.limit == 200000
    assert err.used == 199975
    assert err.retry_delay_seconds == 1358.0
    assert "22 minute(s) 38 second(s)" in str(err)


def test_tpd_exhaustion_prevents_concurrent_lectures_from_issuing_requests(monkeypatch):
    """Verify that once TPD exhaustion is recorded, subsequent generation requests from any
    faculty account/lecture are rejected immediately without issuing provider API calls."""
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    # Record daily quota exhaustion with 1358s delay
    coordinator.record_daily_quota_exhaustion(
        delay_seconds=1358.0,
        metric="TPD",
        limit=200000,
        used=199975,
    )

    mock_client = MagicMock()
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)
    sleeper = MagicMock()

    # Attempt second lecture generation request
    with pytest.raises(DailyQuotaExceededError) as exc_info:
        call_groq_llm("prompt for lecture 2", sleeper=sleeper, coordinator=coordinator)

    # Provider API was NEVER called
    mock_client.chat.completions.create.assert_not_called()
    # Worker was NOT blocked sleeping
    sleeper.assert_not_called()
    assert "daily token quota (TPD) is currently exhausted" in str(exc_info.value)


# ============================================================================
# 3. Server-Side JSON Validation Error Tests
# ============================================================================

def test_groq_json_validation_error_bounded_retry_and_clear_error_message(monkeypatch):
    """Verify that when Groq returns HTTP 400 json_validate_failed:
    1. It does NOT blindly loop 5 times.
    2. It executes at most 1 retry with reinforced strict formatting.
    3. If retry also fails, it raises GroqJsonValidationError with failed_generation.
    """
    mock_client = MagicMock()
    json_err = MockAPIStatusError(
        "Failed to validate JSON",
        status_code=400,
        body={
            "error": {
                "message": "Failed to validate JSON",
                "type": "invalid_request_error",
                "code": "json_validate_failed",
                "failed_generation": "```json\n{\"broken\": true"
            }
        }
    )
    mock_client.chat.completions.create.side_effect = json_err
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleeper = MagicMock()
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    with pytest.raises(GroqJsonValidationError) as exc_info:
        call_groq_llm(
            "test prompt",
            max_retries=5,
            sleeper=sleeper,
            coordinator=coordinator,
        )

    # Exactly 2 calls (initial + 1 bounded retry), NOT 5 calls
    assert mock_client.chat.completions.create.call_count == 2
    assert exc_info.value.failed_generation == "```json\n{\"broken\": true"
    assert "Failed to validate JSON" in str(exc_info.value)


def test_groq_json_validation_recovers_on_second_attempt(monkeypatch):
    """Verify that if Groq returns json_validate_failed on attempt 1, the reinforced retry succeeds."""
    mock_client = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = '{"notes_markdown": "Recovered JSON notes", "summary_text": "Sum", "flashcards": [], "quizzes": [], "glossary": []}'
    mock_response = MagicMock(choices=[mock_choice])

    json_err = MockAPIStatusError(
        "Failed to validate JSON",
        status_code=400,
        body={"error": {"code": "json_validate_failed", "message": "Failed to validate JSON"}}
    )
    mock_client.chat.completions.create.side_effect = [json_err, mock_response]
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    result = call_groq_llm("test prompt", max_retries=3, coordinator=coordinator)

    assert "Recovered JSON notes" in result
    assert mock_client.chat.completions.create.call_count == 2


# ============================================================================
# 4. Transient TPM Rate Limit Tests (Preserved Behavior)
# ============================================================================

def test_call_groq_llm_succeeds_on_first_attempt(monkeypatch):
    """Verify call_groq_llm returns content directly when the provider succeeds."""
    mock_client = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = '{"status": "ok"}'
    mock_response = MagicMock(choices=[mock_choice])
    mock_client.chat.completions.create.return_value = mock_response

    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleeper = MagicMock()
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    result = call_groq_llm("test prompt", sleeper=sleeper, coordinator=coordinator)

    assert result == '{"status": "ok"}'
    sleeper.assert_not_called()
    assert mock_client.chat.completions.create.call_count == 1


def test_call_groq_llm_retries_on_429_with_parsed_delay(monkeypatch):
    """Verify call_groq_llm extracts transient 429 delay, sleeps the recommended duration, and succeeds on retry."""
    mock_client = MagicMock()
    mock_choice = MagicMock()
    mock_choice.message.content = '{"notes_markdown": "Success after 429"}'
    mock_response = MagicMock(choices=[mock_choice])

    rate_limit_err = MockAPIStatusError(
        "Rate limit reached on TPM. Please try again in 5.0s.",
        status_code=429,
        body={"error": {"message": "Please try again in 5.0s."}},
    )

    mock_client.chat.completions.create.side_effect = [rate_limit_err, mock_response]
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleep_calls: List[float] = []

    def mock_sleeper(seconds: float):
        sleep_calls.append(seconds)

    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    result = call_groq_llm(
        "test prompt",
        max_retries=3,
        sleeper=mock_sleeper,
        coordinator=coordinator,
    )

    assert result == '{"notes_markdown": "Success after 429"}'
    assert mock_client.chat.completions.create.call_count == 2
    assert len(sleep_calls) == 1
    assert sleep_calls[0] >= 5.0


def test_call_groq_llm_exhausts_retries_raises_rate_limit_exceeded_error(monkeypatch):
    """Verify call_groq_llm exhausts retries on transient errors and raises RateLimitExceededError."""
    mock_client = MagicMock()
    rate_limit_err = MockAPIStatusError("Rate limit TPM 429", status_code=429)
    mock_client.chat.completions.create.side_effect = rate_limit_err
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleep_calls: List[float] = []
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    with pytest.raises(RateLimitExceededError, match="Groq rate limit retries exhausted after 3 attempts"):
        call_groq_llm(
            "test prompt",
            max_retries=3,
            initial_backoff=1.0,
            sleeper=lambda s: sleep_calls.append(s),
            coordinator=coordinator,
        )

    assert mock_client.chat.completions.create.call_count == 3
    assert len(sleep_calls) == 2


def test_call_groq_llm_non_retryable_error_aborts_immediately(monkeypatch):
    """Verify permanent non-retryable errors (e.g. 401 Auth) abort on attempt 1 without sleeping or retrying."""
    mock_client = MagicMock()
    auth_err = MockAPIStatusError("Invalid API Key provided", status_code=401)
    mock_client.chat.completions.create.side_effect = auth_err
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleeper = MagicMock()
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    with pytest.raises(GenerationError, match="Non-retryable Groq error"):
        call_groq_llm("test prompt", max_retries=5, sleeper=sleeper, coordinator=coordinator)

    assert mock_client.chat.completions.create.call_count == 1
    sleeper.assert_not_called()


def test_call_groq_llm_ordinary_http_400_aborts_immediately_without_retrying(monkeypatch):
    """Verify ordinary HTTP 400 Bad Request (not json_validate_failed) aborts immediately on attempt 1."""
    mock_client = MagicMock()
    bad_req_err = MockAPIStatusError(
        "Invalid model parameter",
        status_code=400,
        body={"error": {"type": "invalid_request_error", "message": "Invalid model parameter", "code": "parameter_invalid"}}
    )
    mock_client.chat.completions.create.side_effect = bad_req_err
    monkeypatch.setattr("app.services.transcription_service.get_groq_client", lambda: mock_client)

    sleeper = MagicMock()
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    with pytest.raises(GenerationError, match="Non-retryable Groq error"):
        call_groq_llm("test prompt", max_retries=5, sleeper=sleeper, coordinator=coordinator)

    # Exactly 1 call — ordinary HTTP 400 must NOT be retried
    assert mock_client.chat.completions.create.call_count == 1
    sleeper.assert_not_called()


# ============================================================================
# 5. Inter-Segment Pacing Tests
# ============================================================================

def test_inter_segment_pacing_called_between_successive_segments(test_db, monkeypatch):
    """Verify configurable pacing delay is invoked between segments, but not before the first segment."""
    session = test_db["session"]
    lec = test_db["lecture"]

    p1 = "Segment 1 text about consensus. " * 50
    p2 = "Segment 2 text about Paxos algorithm. " * 50
    p3 = "Segment 3 text about Raft leader election. " * 50
    full_text = f"{p1}\n\n{p2}\n\n{p3}"

    t = Transcript(
        lecture_id=lec.id,
        raw_text=full_text,
        corrected_text=full_text,
        status="completed",
    )
    session.add(t)
    session.commit()

    sleep_calls: List[float] = []

    def mock_sleeper(seconds: float):
        sleep_calls.append(seconds)

    def mock_llm(prompt: str, **kwargs) -> str:
        if "concept_edges" in prompt:
            return json.dumps({"concept_edges": []})
        return json.dumps({
            "notes_markdown": "# Notes",
            "summary_text": "Summary",
            "flashcards": [],
            "quizzes": [],
            "glossary": [],
        })

    monkeypatch.setattr(generation_service, "call_groq_llm", mock_llm)

    process_lecture_generation(
        session,
        lec.id,
        max_retries=1,
        backoff_seconds=0.0,
        inter_segment_delay=2.0,
        sleeper=mock_sleeper,
    )

    pacing_sleeps = [s for s in sleep_calls if s == 2.0]
    assert len(pacing_sleeps) == 2


def test_inter_segment_pacing_zero_delay_skips_sleep(test_db, monkeypatch):
    """Verify that passing inter_segment_delay=0.0 skips pacing sleep entirely."""
    session = test_db["session"]
    lec = test_db["lecture"]

    p1 = "Segment 1 text about consensus. " * 100
    p2 = "Segment 2 text about Paxos algorithm. " * 100
    full_text = f"{p1}\n\n{p2}"

    t = Transcript(
        lecture_id=lec.id,
        raw_text=full_text,
        corrected_text=full_text,
        status="completed",
    )
    session.add(t)
    session.commit()

    sleeper = MagicMock()

    def mock_llm(prompt: str, **kwargs) -> str:
        if "concept_edges" in prompt:
            return json.dumps({"concept_edges": []})
        return json.dumps({
            "notes_markdown": "# Notes",
            "summary_text": "Summary",
            "flashcards": [],
            "quizzes": [],
            "glossary": [],
        })

    monkeypatch.setattr(generation_service, "call_groq_llm", mock_llm)

    process_lecture_generation(
        session,
        lec.id,
        max_retries=1,
        backoff_seconds=0.0,
        inter_segment_delay=0.0,
        sleeper=sleeper,
    )

    sleeper.assert_not_called()


# ============================================================================
# 6. Concurrency Coordination Tests
# ============================================================================

def test_concurrency_coordinator_shares_cooldown_across_threads():
    """Verify that when one thread records a 429 rate limit cooldown, subsequent threads respect it."""
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)

    coordinator.record_rate_limit(1.5, jitter=0.0)

    sleep_calls: List[float] = []

    def mock_sleeper(seconds: float):
        sleep_calls.append(seconds)

    with coordinator.slot(sleeper=mock_sleeper):
        pass

    assert len(sleep_calls) == 1
    assert 1.4 <= sleep_calls[0] <= 1.6


def test_concurrency_coordinator_serializes_requests():
    """Verify mutex serializes active execution slots across threads."""
    coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.0)
    execution_order: List[str] = []
    active_count = [0]
    max_concurrent = [0]

    def worker(worker_id: str):
        with coordinator.slot():
            active_count[0] += 1
            if active_count[0] > max_concurrent[0]:
                max_concurrent[0] = active_count[0]
            time.sleep(0.02)
            execution_order.append(worker_id)
            active_count[0] -= 1

    t1 = threading.Thread(target=worker, args=("T1",))
    t2 = threading.Thread(target=worker, args=("T2",))

    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(execution_order) == 2
    assert max_concurrent[0] == 1


# ============================================================================
# 7. End-to-End Orchestration, Recovery, & Persistence Tests
# ============================================================================

def test_generation_recovers_after_rate_limit_and_persists_draft(test_db, monkeypatch):
    """Verify end-to-end recovery: lecture transitions to 'draft', clears errors, and persists items atomically."""
    session = test_db["session"]
    lec = test_db["lecture"]
    lec.status = "generation_failed"
    lec.generation_error_message = "Previous 429 failure"
    session.commit()

    t = Transcript(
        lecture_id=lec.id,
        raw_text="Raw consensus transcript.",
        corrected_text="Byzantine fault tolerance in distributed computing.",
        status="completed",
    )
    session.add(t)
    session.commit()

    call_count = {"count": 0}

    def mock_llm_with_one_429(prompt: str, **kwargs) -> str:
        call_count["count"] += 1
        if call_count["count"] == 1:
            raise MockAPIStatusError(
                "Please try again in 1.5s.",
                status_code=429,
                body={"error": {"message": "Please try again in 1.5s."}},
            )
        if "concept_edges" in prompt:
            return json.dumps({"concept_edges": [{"source_term": "BFT", "target_term": "Consensus", "relationship_label": "ensures"}]})
        return json.dumps({
            "notes_markdown": "# BFT Notes\nRobust consensus under adversarial conditions.",
            "summary_text": "Summary of BFT consensus.",
            "flashcards": [{"question": "What is BFT?", "answer": "Byzantine Fault Tolerance"}],
            "quizzes": [{
                "question": "What fraction of nodes can be faulty?",
                "options": ["1/3", "1/2", "2/3", "None"],
                "correct_answer": "1/3",
                "explanation": "BFT requires at most 1/3 Byzantine nodes."
            }],
            "glossary": [{"term": "BFT", "definition": "Byzantine Fault Tolerance"}]
        })

    monkeypatch.setattr(generation_service, "call_groq_llm", mock_llm_with_one_429)

    sleep_calls: List[float] = []
    updated_lec = process_lecture_generation(
        session,
        lec.id,
        max_retries=3,
        backoff_seconds=1.0,
        inter_segment_delay=0.0,
        sleeper=lambda s: sleep_calls.append(s),
    )

    assert updated_lec.status == "draft"
    assert updated_lec.generation_error_message is None
    assert len(sleep_calls) >= 1
    assert sleep_calls[0] >= 1.5

    note = session.query(Note).filter(Note.lecture_id == lec.id).first()
    assert note is not None
    assert "BFT Notes" in note.markdown_content
    assert session.query(Flashcard).filter(Flashcard.lecture_id == lec.id).count() == 1
    assert session.query(Quiz).filter(Quiz.lecture_id == lec.id).count() == 1
    assert session.query(Glossary).filter(Glossary.lecture_id == lec.id).count() == 1

    session.refresh(t)
    assert t.status == "completed"
    assert t.corrected_text == "Byzantine fault tolerance in distributed computing."


def test_generation_tpd_failure_sets_informative_message_and_preserves_transcript(test_db, monkeypatch):
    """Verify that when TPD exhaustion occurs:
    1. Lecture status becomes generation_failed.
    2. generation_error_message contains provider reset duration and quota details.
    3. Transcript remains intact with status=completed.
    4. 0 partial rows persisted.
    """
    session = test_db["session"]
    lec = test_db["lecture"]

    t = Transcript(
        lecture_id=lec.id,
        raw_text="Raw consensus transcript preserved.",
        corrected_text="Preserved corrected text.",
        status="completed",
    )
    session.add(t)
    session.commit()

    tpd_msg = (
        "Rate limit reached for model openai/gpt-oss-20b in organization org_01kq1qhfz9favvd8s56tpwnh5m "
        "on tokens per day (TPD): Limit 200000, Used 199975, Requested 3170. Please try again in 22m38s."
    )
    tpd_err = MockAPIStatusError(
        tpd_msg,
        status_code=429,
        body={"error": {"code": "rate_limit_exceeded", "type": "tokens", "message": tpd_msg}},
    )

    def mock_llm_tpd(prompt: str, **kwargs) -> str:
        raise tpd_err

    monkeypatch.setattr(generation_service, "call_groq_llm", mock_llm_tpd)

    with pytest.raises(GenerationError, match="Generation orchestration failed"):
        process_lecture_generation(session, lec.id, max_retries=3, backoff_seconds=0.0)

    session.refresh(lec)
    assert lec.status == "generation_failed"
    assert "AI provider daily token quota exceeded" in lec.generation_error_message
    assert "200,000" in lec.generation_error_message
    assert "22 minute(s) 38 second(s)" in lec.generation_error_message

    # 0 partial rows persisted
    assert session.query(Note).filter(Note.lecture_id == lec.id).count() == 0
    assert session.query(Flashcard).filter(Flashcard.lecture_id == lec.id).count() == 0
    assert session.query(Quiz).filter(Quiz.lecture_id == lec.id).count() == 0
    assert session.query(Glossary).filter(Glossary.lecture_id == lec.id).count() == 0

    # Transcript completely untouched
    session.refresh(t)
    assert t.status == "completed"
    assert t.raw_text == "Raw consensus transcript preserved."
    assert t.corrected_text == "Preserved corrected text."


def test_generation_permanent_failure_marks_failed_and_preserves_transcript(test_db, monkeypatch):
    """Verify permanent failure marks lecture 'generation_failed', records honest message, and leaves 0 partial rows."""
    session = test_db["session"]
    lec = test_db["lecture"]

    t = Transcript(
        lecture_id=lec.id,
        raw_text="Raw consensus transcript preserved.",
        corrected_text="Preserved corrected text.",
        status="completed",
    )
    session.add(t)
    session.commit()

    def mock_llm_auth_fail(prompt: str, **kwargs) -> str:
        raise MockAPIStatusError("Invalid API Key provided", status_code=401)

    monkeypatch.setattr(generation_service, "call_groq_llm", mock_llm_auth_fail)

    with pytest.raises(GenerationError, match="Generation orchestration failed"):
        process_lecture_generation(session, lec.id, max_retries=3, backoff_seconds=0.0)

    session.refresh(lec)
    assert lec.status == "generation_failed"
    assert "Invalid API Key provided" in lec.generation_error_message

    assert session.query(Note).filter(Note.lecture_id == lec.id).count() == 0
    assert session.query(Flashcard).filter(Flashcard.lecture_id == lec.id).count() == 0
    assert session.query(Quiz).filter(Quiz.lecture_id == lec.id).count() == 0
    assert session.query(Glossary).filter(Glossary.lecture_id == lec.id).count() == 0

    session.refresh(t)
    assert t.status == "completed"
    assert t.raw_text == "Raw consensus transcript preserved."
    assert t.corrected_text == "Preserved corrected text."
