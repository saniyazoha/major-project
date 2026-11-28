import contextlib
from datetime import datetime, timezone
from enum import Enum
import inspect
import json
import logging
import random
import re
import threading
import time
from typing import Optional, List, Dict, Any, Callable, Tuple, Union
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.models.note import Note
from app.models.flashcard import Flashcard
from app.models.quiz import Quiz
from app.models.glossary import Glossary
from app.models.note_embedding import NoteEmbedding
from app.services import (
    transcription_service,
    subject_glossary_service,
    search_service,
    embedding_service,
    concept_extraction_service,
)
from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_GENERATION_RETRIES = 3
INITIAL_BACKOFF_SECONDS = 1.0

DEFAULT_RATE_LIMIT_RETRIES = 5
DEFAULT_RATE_LIMIT_INITIAL_BACKOFF = 2.0
DEFAULT_MAX_WAIT_SECONDS = 60.0
DEFAULT_INTER_SEGMENT_DELAY = 1.0

# Threshold for safe background-task waits. Any delay greater than this represents
# a long daily quota (TPD/RPD) lockout and must NOT block the worker or retry prematurely.
MAX_TRANSIENT_RETRY_WAIT_SECONDS = 60.0

# Bounded retries for server-side JSON validation failure
MAX_JSON_VALIDATION_RETRIES = 1


class GenerationError(Exception):
    """Base exception raised when generation service processing fails."""
    pass


class GenerationParseError(GenerationError):
    """Custom exception raised when LLM response JSON parsing or schema validation fails."""
    pass


class NonRetryableGenerationError(GenerationError):
    """Custom exception raised for permanent non-retryable LLM errors (auth, bad request, not found)."""
    pass


class RateLimitExceededError(GenerationError):
    """Custom exception raised when transient (TPM/RPM) rate limit retries are exhausted."""
    pass


class DailyQuotaExceededError(GenerationError):
    """Custom exception raised when provider daily token/request quota (TPD/RPD) is exhausted."""
    def __init__(
        self,
        message: str,
        retry_delay_seconds: Optional[float] = None,
        metric: Optional[str] = "TPD",
        limit: Optional[int] = None,
        used: Optional[int] = None,
    ):
        super().__init__(message)
        self.retry_delay_seconds = retry_delay_seconds
        self.metric = metric
        self.limit = limit
        self.used = used


class GroqJsonValidationError(GenerationError):
    """Custom exception raised when Groq returns HTTP 400 json_validate_failed."""
    def __init__(self, message: str, failed_generation: Optional[str] = None):
        super().__init__(message)
        self.failed_generation = failed_generation


class QuestionLimitExceededError(GenerationError):
    """Custom exception raised when student daily Ask AI question limit is reached."""
    def __init__(self, message: str, limit: int, remaining: int = 0):
        super().__init__(message)
        self.limit = limit
        self.remaining = remaining


class RateLimitScope(str, Enum):
    DAILY = "daily"          # TPD (tokens per day) or RPD (requests per day)
    SHORT_TERM = "transient" # TPM (tokens per minute) or RPM (requests per minute)
    UNKNOWN = "unknown"


def format_duration(seconds: Optional[float]) -> str:
    """Format duration in seconds into human-readable minutes and seconds."""
    if seconds is None:
        return "a short period"
    s = int(round(seconds))
    if s >= 3600:
        h = s // 3600
        rem_m = (s % 3600) // 60
        return f"{h} hour(s) {rem_m} minute(s)" if rem_m else f"{h} hour(s)"
    elif s >= 60:
        m = s // 60
        rem_s = s % 60
        return f"{m} minute(s) {rem_s} second(s)" if rem_s else f"{m} minute(s)"
    else:
        return f"{s} second(s)"

def extract_usage(response: Any, default_model: str) -> Dict[str, Any]:
    """Safely extract token usage metadata and model identifier from Groq response."""
    usage_info: Dict[str, Any] = {
        "model": default_model,
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
    }
    if response is None:
        return usage_info

    # Model extraction
    model_id = getattr(response, "model", None)
    if isinstance(response, dict):
        model_id = response.get("model", model_id)
    if model_id:
        usage_info["model"] = str(model_id)

    # Usage extraction
    usage = getattr(response, "usage", None)
    if isinstance(response, dict):
        usage = response.get("usage", usage)

    if usage is not None:
        if isinstance(usage, dict):
            usage_info["prompt_tokens"] = usage.get("prompt_tokens")
            usage_info["completion_tokens"] = usage.get("completion_tokens")
            usage_info["total_tokens"] = usage.get("total_tokens")
        else:
            usage_info["prompt_tokens"] = getattr(usage, "prompt_tokens", None)
            usage_info["completion_tokens"] = getattr(usage, "completion_tokens", None)
            usage_info["total_tokens"] = getattr(usage, "total_tokens", None)

    return usage_info


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class ModelCircuitBreaker:
    """Thread-safe per-model circuit breaker tracking availability,
    consecutive failures, cooldowns, and rate limits."""

    def __init__(
        self,
        failure_threshold: int = 2,
        default_cooldown_seconds: float = 60.0,
        quarantine_cooldown_seconds: float = 300.0,
    ):
        self._lock = threading.RLock()
        self._failure_threshold = failure_threshold
        self._default_cooldown_seconds = default_cooldown_seconds
        self._quarantine_cooldown_seconds = quarantine_cooldown_seconds

        self._consecutive_failures: Dict[str, int] = {}
        self._cooldown_until: Dict[str, float] = {}
        self._rate_limited_until: Dict[str, float] = {}
        self._daily_quota_details: Dict[str, Dict[str, Any]] = {}
        self._tripped_reasons: Dict[str, str] = {}
        self._half_open_probes: set[str] = set()

    def get_state(self, model: str) -> CircuitState:
        """Get the current circuit state for a model (CLOSED, OPEN, or HALF_OPEN)."""
        with self._lock:
            now = time.monotonic()
            if self._cooldown_until.get(model, 0.0) > now:
                return CircuitState.OPEN
            if self._rate_limited_until.get(model, 0.0) > now:
                return CircuitState.OPEN
            if self._consecutive_failures.get(model, 0) >= self._failure_threshold:
                return CircuitState.HALF_OPEN
            return CircuitState.CLOSED

    def is_available(self, model: str, allow_half_open_probe: bool = True) -> bool:
        """Check if model is currently available.
        In HALF_OPEN state (cooldown expired after failures), permits a single canary probe."""
        with self._lock:
            state = self.get_state(model)
            if state == CircuitState.CLOSED:
                return True
            if state == CircuitState.OPEN:
                return False
            # State is HALF_OPEN
            if not allow_half_open_probe:
                return False
            if model in self._half_open_probes:
                # Canary probe is already in flight on another thread
                return False
            self._half_open_probes.add(model)
            return True

    def release_probe(self, model: str) -> None:
        """Release half-open canary probe if an invocation aborted without recording success/failure."""
        with self._lock:
            self._half_open_probes.discard(model)

    def get_remaining_cooldown(self, model: str) -> float:
        """Get remaining cooldown duration in seconds (0.0 if available)."""
        with self._lock:
            now = time.monotonic()
            cd = self._cooldown_until.get(model, 0.0) - now
            rl = self._rate_limited_until.get(model, 0.0) - now
            return max(0.0, max(cd, rl))

    def get_trip_reason(self, model: str) -> Optional[str]:
        """Get description of why model is currently unavailable."""
        with self._lock:
            return self._tripped_reasons.get(model)

    def record_success(self, model: str) -> None:
        """Record successful invocation for model, resetting failure counter and cooldown."""
        with self._lock:
            self._half_open_probes.discard(model)
            self._consecutive_failures[model] = 0
            self._cooldown_until[model] = 0.0
            self._rate_limited_until[model] = 0.0
            self._daily_quota_details.pop(model, None)
            self._tripped_reasons.pop(model, None)

    def record_rate_limit(
        self,
        model: str,
        delay_seconds: float,
        is_daily: bool = False,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record transient or daily rate limit for a specific model."""
        with self._lock:
            self._half_open_probes.discard(model)
            now = time.monotonic()
            target_time = now + max(0.0, delay_seconds)
            current_target = self._rate_limited_until.get(model, 0.0)
            if target_time > current_target:
                self._rate_limited_until[model] = target_time

            metric = details.get("metric", "TPD" if is_daily else "TPM") if details else ("TPD" if is_daily else "TPM")
            if is_daily:
                self._daily_quota_details[model] = details or {"metric": metric, "cooldown_until": target_time}
                self._tripped_reasons[model] = f"Daily quota ({metric}) exhausted until monotonic {target_time:.1f}"
            else:
                self._tripped_reasons[model] = f"Rate limit ({metric}) active for {delay_seconds:.1f}s"

    def record_failure(
        self,
        model: str,
        error: Exception,
        cooldown_seconds: Optional[float] = None,
    ) -> bool:
        """Record execution failure for model.
        Returns True if circuit breaker was tripped into cooldown.
        """
        with self._lock:
            self._half_open_probes.discard(model)
            now = time.monotonic()
            msg = str(error).lower()
            status_code = getattr(error, "status_code", None)

            # Check if model is unsupported/not found
            is_not_found = (
                status_code == 404
                or "not_found" in msg
                or "model not found" in msg
                or "does not exist" in msg
                or "decommissioned" in msg
                or "invalid model" in msg
            )

            if is_not_found:
                effective_cd = cooldown_seconds or self._quarantine_cooldown_seconds
                self._cooldown_until[model] = now + effective_cd
                self._consecutive_failures[model] = self._failure_threshold
                self._tripped_reasons[model] = f"Model not found or unsupported: {str(error)[:100]}"
                logger.warning(
                    f"Model '{model}' quarantined for {effective_cd:.0f}s: {str(error)}"
                )
                return True

            count = self._consecutive_failures.get(model, 0) + 1
            self._consecutive_failures[model] = count

            if count >= self._failure_threshold:
                effective_cd = cooldown_seconds or self._default_cooldown_seconds
                self._cooldown_until[model] = now + effective_cd
                self._tripped_reasons[model] = f"Consecutive failures ({count}): {str(error)[:100]}"
                logger.warning(
                    f"Model '{model}' tripped circuit breaker ({count} failures). Cooldown {effective_cd:.0f}s."
                )
                return True

            return False

    def reset(self, model: Optional[str] = None) -> None:
        """Reset state for specified model or all models."""
        with self._lock:
            if model is not None:
                self._half_open_probes.discard(model)
                self._consecutive_failures[model] = 0
                self._cooldown_until[model] = 0.0
                self._rate_limited_until[model] = 0.0
                self._daily_quota_details.pop(model, None)
                self._tripped_reasons.pop(model, None)
            else:
                self._half_open_probes.clear()
                self._consecutive_failures.clear()
                self._cooldown_until.clear()
                self._rate_limited_until.clear()
                self._daily_quota_details.clear()
                self._tripped_reasons.clear()


class LectureUsageTracker:
    """Thread-safe registry for recording LLM model and token usage per call and per lecture."""

    def __init__(self):
        self._lock = threading.RLock()
        self._lecture_usage: Dict[int, Dict[str, Any]] = {}

    def record_call_usage(
        self,
        lecture_id: int,
        model: str,
        usage_dict: Optional[Dict[str, Any]],
        segment_index: Optional[int] = None,
    ) -> None:
        """Record token usage for an individual provider call within a lecture."""
        with self._lock:
            if lecture_id not in self._lecture_usage:
                self._lecture_usage[lecture_id] = {
                    "lecture_id": lecture_id,
                    "model_used": model,
                    "models_attempted": [],
                    "calls": [],
                    "total_prompt_tokens": 0,
                    "total_completion_tokens": 0,
                    "total_tokens": 0,
                    "has_token_data": False,
                }

            entry = self._lecture_usage[lecture_id]
            entry["model_used"] = model
            if model not in entry["models_attempted"]:
                entry["models_attempted"].append(model)

            safe_usage = {
                "segment_index": segment_index,
                "model": model,
                "prompt_tokens": usage_dict.get("prompt_tokens") if usage_dict else None,
                "completion_tokens": usage_dict.get("completion_tokens") if usage_dict else None,
                "total_tokens": usage_dict.get("total_tokens") if usage_dict else None,
            }
            entry["calls"].append(safe_usage)

            p_tok = safe_usage["prompt_tokens"]
            c_tok = safe_usage["completion_tokens"]
            t_tok = safe_usage["total_tokens"]

            if p_tok is not None:
                entry["total_prompt_tokens"] += p_tok
                entry["has_token_data"] = True
            if c_tok is not None:
                entry["total_completion_tokens"] += c_tok
                entry["has_token_data"] = True
            if t_tok is not None:
                entry["total_tokens"] += t_tok
                entry["has_token_data"] = True
            elif p_tok is not None or c_tok is not None:
                entry["total_tokens"] += (p_tok or 0) + (c_tok or 0)

    def get_lecture_usage(self, lecture_id: int) -> Optional[Dict[str, Any]]:
        """Retrieve aggregated usage metadata for a lecture."""
        with self._lock:
            info = self._lecture_usage.get(lecture_id)
            if not info:
                return None
            return {
                "lecture_id": info["lecture_id"],
                "model_used": info["model_used"],
                "models_attempted": list(info["models_attempted"]),
                "prompt_tokens": info["total_prompt_tokens"] if info["has_token_data"] else None,
                "completion_tokens": info["total_completion_tokens"] if info["has_token_data"] else None,
                "total_tokens": info["total_tokens"] if info["has_token_data"] else None,
                "calls_count": len(info["calls"]),
                "calls": list(info["calls"]),
            }

    def clear(self, lecture_id: Optional[int] = None) -> None:
        """Clear recorded usage for a specific lecture or all lectures."""
        with self._lock:
            if lecture_id is not None:
                self._lecture_usage.pop(lecture_id, None)
            else:
                self._lecture_usage.clear()


default_circuit_breaker = ModelCircuitBreaker()
default_usage_tracker = LectureUsageTracker()




def is_json_validation_error(err: Exception) -> bool:
    """Check if error represents a Groq server-side json_validate_failed error."""
    if isinstance(err, GroqJsonValidationError):
        return True

    body = getattr(err, "body", None)
    if isinstance(body, dict):
        err_dict = body.get("error", {})
        if isinstance(err_dict, dict) and err_dict.get("code") == "json_validate_failed":
            return True

    msg = str(err).lower()
    if "json_validate_failed" in msg or "failed to validate json" in msg:
        return True

    return False


def is_non_retryable_error(err: Exception) -> bool:
    """Check if an exception represents a permanent, non-retryable error."""
    if isinstance(err, NonRetryableGenerationError):
        return True

    # JSON validation error is classified separately
    if is_json_validation_error(err):
        return False

    # Daily quota error is classified separately
    if isinstance(err, DailyQuotaExceededError):
        return False

    # Rate limit errors are classified separately
    if is_rate_limit_error(err):
        return False

    try:
        import groq
        if isinstance(err, (
            groq.AuthenticationError,
            groq.PermissionDeniedError,
            groq.NotFoundError,
            groq.BadRequestError,
            groq.UnprocessableEntityError,
        )):
            # Distinguish json_validate_failed (which is a BadRequestError)
            if is_json_validation_error(err):
                return False
            return True
    except ImportError:
        pass

    status_code = getattr(err, "status_code", None)
    if status_code in (401, 403, 404, 422):
        return True
    if status_code == 400:
        if is_json_validation_error(err):
            return False
        return True

    msg = str(err).lower()
    if any(keyword in msg for keyword in [
        "invalid_api_key",
        "authentication failed",
        "invalid api key",
        "permission_denied",
        "not_found",
        "model not found",
    ]):
        return True

    return False


def is_rate_limit_error(err: Exception) -> bool:
    """Check if an exception represents a rate limit (HTTP 429) error."""
    if isinstance(err, (RateLimitExceededError, DailyQuotaExceededError)):
        return True

    try:
        import groq
        if isinstance(err, groq.RateLimitError):
            return True
    except ImportError:
        pass

    status_code = getattr(err, "status_code", None)
    if status_code == 429:
        return True

    msg = str(err).lower()
    if "429" in msg or "rate limit" in msg or "rate_limit" in msg or "tokens per minute" in msg or "tokens per day" in msg:
        return True

    return False


def parse_retry_delay(err: Exception) -> Optional[float]:
    """Extract recommended retry delay in seconds from HTTP headers or error message."""
    # 1. Inspect response headers
    response = getattr(err, "response", None)
    if response is not None:
        headers = getattr(response, "headers", None)
        if headers:
            for header_key in ("retry-after", "Retry-After", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
                val = headers.get(header_key)
                if val:
                    val_str = str(val).strip()
                    m = re.match(r"^([\d\.]+)", val_str)
                    if m:
                        try:
                            parsed = float(m.group(1))
                            if parsed >= 0:
                                return parsed
                        except ValueError:
                            pass

    # 2. Inspect error message or body
    msg = str(err)
    body = getattr(err, "body", None)
    if isinstance(body, dict):
        error_dict = body.get("error", {})
        if isinstance(error_dict, dict):
            msg = f"{msg} {error_dict.get('message', '')}"

    # Match hours + minutes + seconds: "try again in 1h22m38s" or "try again in 22m38s"
    m_hms = re.search(r"(?:try again in|retry after)\s+(?:(\d+)h\s*)?(?:(\d+)m\s*)?(\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
    if m_hms:
        h = float(m_hms.group(1) or 0)
        m = float(m_hms.group(2) or 0)
        s = float(m_hms.group(3) or 0)
        total = h * 3600.0 + m * 60.0 + s
        if total > 0:
            return total

    # Match milliseconds: "try again in 500ms"
    m_ms = re.search(r"(?:try again in|retry after)\s+([\d\.]+)\s*ms", msg, re.IGNORECASE)
    if m_ms:
        try:
            return float(m_ms.group(1)) / 1000.0
        except ValueError:
            pass

    # Match minutes only: "try again in 2m" or "try again in 2 minutes"
    m_m = re.search(r"(?:try again in|retry after)\s+(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|m(?![a-zA-Z]))", msg, re.IGNORECASE)
    if m_m:
        try:
            return float(m_m.group(1)) * 60.0
        except ValueError:
            pass

    # Match seconds only: "try again in 8.377499999s" or "try again in 8s" or "retry after 10 seconds"
    m_s = re.search(r"(?:try again in|retry after)\s+([\d\.]+)\s*(?:seconds?|secs?|s(?![a-zA-Z]))", msg, re.IGNORECASE)
    if m_s:
        try:
            return float(m_s.group(1))
        except ValueError:
            pass

    return None


def classify_rate_limit(err: Exception) -> Dict[str, Any]:
    """Parse provider rate-limit error code, type, metric, quota values, and scope."""
    msg = str(err)
    body = getattr(err, "body", None)
    err_code = None
    err_type = None
    if isinstance(body, dict):
        error_dict = body.get("error", {})
        if isinstance(error_dict, dict):
            msg = f"{msg} {error_dict.get('message', '')}"
            err_code = error_dict.get("code")
            err_type = error_dict.get("type")

    # Check for daily vs transient metrics
    is_daily = bool(re.search(r"\b(TPD|RPD|tokens per day|requests per day)\b", msg, re.IGNORECASE))
    is_transient = bool(re.search(r"\b(TPM|RPM|tokens per minute|requests per minute)\b", msg, re.IGNORECASE))

    # Metric extraction
    m_metric = re.search(r"\b(TPD|TPM|RPD|RPM)\b", msg, re.IGNORECASE)
    metric = m_metric.group(1).upper() if m_metric else ("TPD" if is_daily else ("TPM" if is_transient else None))

    # Quota values
    m_limit = re.search(r"Limit\s+(\d+)", msg, re.IGNORECASE)
    m_used = re.search(r"Used\s+(\d+)", msg, re.IGNORECASE)
    m_req = re.search(r"Requested\s+(\d+)", msg, re.IGNORECASE)

    delay = parse_retry_delay(err)

    # Determine scope:
    # If explicitly identified as daily, OR if recommended retry delay exceeds max transient wait (> 60s)
    if is_daily or (delay is not None and delay > MAX_TRANSIENT_RETRY_WAIT_SECONDS):
        scope = RateLimitScope.DAILY
    elif is_transient:
        scope = RateLimitScope.SHORT_TERM
    else:
        scope = RateLimitScope.UNKNOWN

    return {
        "scope": scope,
        "is_daily": scope == RateLimitScope.DAILY,
        "metric": metric or ("TPD" if scope == RateLimitScope.DAILY else "TPM"),
        "limit": int(m_limit.group(1)) if m_limit else None,
        "used": int(m_used.group(1)) if m_used else None,
        "requested": int(m_req.group(1)) if m_req else None,
        "retry_delay": delay,
        "error_code": err_code,
        "error_type": err_type,
    }


def compute_backoff_delay(
    attempt: int,
    retry_delay: Optional[float] = None,
    initial_backoff: float = DEFAULT_RATE_LIMIT_INITIAL_BACKOFF,
    max_wait: float = DEFAULT_MAX_WAIT_SECONDS,
    jitter_factor: float = 0.5,
) -> float:
    """Calculate wait delay for a retry attempt respecting provider guidance and applying jitter.

    For transient provider delays (<= MAX_TRANSIENT_RETRY_WAIT_SECONDS), respects the exact delay + jitter.
    For exponential backoff, applies exponential progression capped at max_wait.
    """
    if retry_delay is not None and retry_delay > 0:
        jitter = random.uniform(0.1, jitter_factor)
        delay = retry_delay + jitter
        return min(delay, max_wait)
    else:
        base = initial_backoff * (2 ** (attempt - 1))
        jitter = random.uniform(0.0, jitter_factor * base) if base > 0 else 0.0
        delay = base + jitter
        return min(delay, max_wait)


class GroqConcurrencyCoordinator:
    """Coordinates Groq LLM calls across concurrent threads with per-model quota tracking,
    TPM rate limit handling, and inter-request spacing."""

    def __init__(self, min_interval_seconds: float = 1.0):
        self._lock = threading.RLock()
        self._request_mutex = threading.Lock()
        self._cooldown_until: float = 0.0
        self._daily_quota_cooldown_until: float = 0.0
        self._daily_quota_details: Optional[Dict[str, Any]] = None
        self._daily_quota_by_model: Dict[str, Dict[str, Any]] = {}
        self._last_request_time: float = 0.0
        self._min_interval_seconds: float = min_interval_seconds

    def check_daily_quota(self, model: Optional[str] = None) -> None:
        """Fast pre-check to reject requests immediately if daily quota is currently exhausted."""
        with self._lock:
            now = time.monotonic()
            # 1. Check global daily quota first (if set, applies to all models)
            if self._daily_quota_cooldown_until > now:
                remaining = self._daily_quota_cooldown_until - now
                details = self._daily_quota_details or {}
                metric = details.get("metric", "TPD")
                limit = details.get("limit")
                used = details.get("used")
                limit_str = f" Limit: {limit:,}." if limit else ""
                used_str = f" Used: {used:,}." if used else ""
                raise DailyQuotaExceededError(
                    f"AI provider daily token quota ({metric}) is currently exhausted.{limit_str}{used_str} "
                    f"Daily quota resets in approximately {format_duration(remaining)}. "
                    f"Requests are paused until the quota resets.",
                    retry_delay_seconds=remaining,
                    metric=metric,
                    limit=limit,
                    used=used,
                )

            # 2. Check per-model daily quota if model specified
            if model is not None:
                info = self._daily_quota_by_model.get(model)
                if info and info.get("cooldown_until", 0.0) > now:
                    remaining = info["cooldown_until"] - now
                    metric = info.get("metric", "TPD")
                    limit = info.get("limit")
                    used = info.get("used")
                    limit_str = f" Limit: {limit:,}." if limit else ""
                    used_str = f" Used: {used:,}." if used else ""
                    raise DailyQuotaExceededError(
                        f"AI provider daily token quota ({metric}) is currently exhausted for '{model}'.{limit_str}{used_str} "
                        f"Daily quota resets in approximately {format_duration(remaining)}. "
                        f"Requests are paused until the quota resets.",
                        retry_delay_seconds=remaining,
                        metric=metric,
                        limit=limit,
                        used=used,
                    )

    @contextlib.contextmanager
    def slot(self, sleeper: Callable[[float], None] = time.sleep, model: Optional[str] = None):
        """Acquire execution slot respecting cooldown, daily quota, and spacing."""
        self.check_daily_quota(model=model)

        with self._request_mutex:
            self.check_daily_quota(model=model)
            with self._lock:
                now = time.monotonic()
                if self._cooldown_until > now:
                    wait_time = self._cooldown_until - now
                    logger.info(f"Groq cooldown active; waiting {wait_time:.2f}s before issuing LLM request.")
                    sleeper(wait_time)
                    now = time.monotonic()

                elapsed = now - self._last_request_time
                if elapsed < self._min_interval_seconds and self._last_request_time > 0:
                    spacing_wait = self._min_interval_seconds - elapsed
                    sleeper(spacing_wait)
                    now = time.monotonic()

                self._last_request_time = now

            try:
                yield
            finally:
                with self._lock:
                    self._last_request_time = time.monotonic()

    def record_rate_limit(self, delay_seconds: float, jitter: float = 0.5) -> None:
        """Record transient (TPM) rate limit occurrence to pause subsequent requests across threads."""
        with self._lock:
            now = time.monotonic()
            cooldown_target = now + delay_seconds + jitter
            if cooldown_target > self._cooldown_until:
                self._cooldown_until = cooldown_target
                logger.warning(
                    f"Groq rate limit cooldown set for {delay_seconds + jitter:.2f}s "
                    f"(until monotonic {self._cooldown_until:.2f})"
                )

    def record_daily_quota_exhaustion(
        self,
        delay_seconds: float,
        metric: Optional[str] = "TPD",
        limit: Optional[int] = None,
        used: Optional[int] = None,
        model: Optional[str] = None,
    ) -> None:
        """Record a daily quota (TPD/RPD) exhaustion with per-model quota tracking."""
        with self._lock:
            now = time.monotonic()
            cooldown_target = now + max(0.0, delay_seconds)
            details = {
                "metric": metric or "TPD",
                "limit": limit,
                "used": used,
                "reset_monotonic": cooldown_target,
                "cooldown_until": cooldown_target,
            }
            if model is not None:
                self._daily_quota_by_model[model] = details
                logger.error(
                    f"Groq daily quota ({metric}) exhausted for model '{model}'. Blocked for {delay_seconds:.1f}s "
                    f"until monotonic {cooldown_target:.2f}"
                )
            else:
                if cooldown_target > self._daily_quota_cooldown_until:
                    self._daily_quota_cooldown_until = cooldown_target
                    self._daily_quota_details = details
                    logger.error(
                        f"Groq daily quota ({metric}) exhausted. Blocked for {delay_seconds:.1f}s "
                        f"until monotonic {self._daily_quota_cooldown_until:.2f}"
                    )

    def mark_cooldown_completed(self) -> None:
        """Clear active transient cooldown once the waiting thread has satisfied the delay."""
        with self._lock:
            self._cooldown_until = 0.0

    def reset(self) -> None:
        """Reset coordinator state."""
        with self._lock:
            self._cooldown_until = 0.0
            self._daily_quota_cooldown_until = 0.0
            self._daily_quota_details = None
            self._daily_quota_by_model.clear()
            self._last_request_time = 0.0


default_groq_coordinator = GroqConcurrencyCoordinator(min_interval_seconds=1.0)
default_ask_ai_coordinator = GroqConcurrencyCoordinator(min_interval_seconds=0.2)


class StudentDailyQuestionLimiter:
    """Thread-safe per-student daily question rate limiter resetting daily at 00:00:00 UTC."""

    def __init__(self, default_limit: int = 15):
        self._lock = threading.RLock()
        self._default_limit = default_limit
        self._usage_counts: Dict[str, int] = {}  # key: f"{student_id}:{utc_date_str}"

    def _get_bucket_key(self, student_id: int, now_utc: Optional[datetime] = None) -> str:
        dt = now_utc if now_utc is not None else datetime.now(timezone.utc)
        return f"{student_id}:{dt.strftime('%Y-%m-%d')}"

    def get_usage(
        self,
        student_id: int,
        limit: Optional[int] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[int, int, int]:
        """Return (used_count, remaining_count, effective_limit)."""
        eff_limit = limit if limit is not None else getattr(settings, "ASK_AI_DAILY_STUDENT_LIMIT", self._default_limit)
        key = self._get_bucket_key(student_id, now_utc)
        with self._lock:
            used = self._usage_counts.get(key, 0)
            remaining = max(0, eff_limit - used)
            return used, remaining, eff_limit

    def check_and_increment(
        self,
        student_id: int,
        limit: Optional[int] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[int, int, int]:
        """Atomically check quota and increment question counter.
        Raises QuestionLimitExceededError if limit has been reached.
        Returns (new_used, remaining, effective_limit).
        """
        eff_limit = limit if limit is not None else getattr(settings, "ASK_AI_DAILY_STUDENT_LIMIT", self._default_limit)
        key = self._get_bucket_key(student_id, now_utc)
        with self._lock:
            used = self._usage_counts.get(key, 0)
            if used >= eff_limit:
                raise QuestionLimitExceededError(
                    f"Daily question limit of {eff_limit} questions reached for today. "
                    f"Your question quota will reset at 00:00 UTC.",
                    limit=eff_limit,
                    remaining=0,
                )
            new_used = used + 1
            self._usage_counts[key] = new_used
            remaining = max(0, eff_limit - new_used)
            return new_used, remaining, eff_limit

    def reset(self, student_id: Optional[int] = None) -> None:
        """Reset counts for testing or administrative reset."""
        with self._lock:
            if student_id is not None:
                prefix = f"{student_id}:"
                keys_to_del = [k for k in self._usage_counts if k.startswith(prefix)]
                for k in keys_to_del:
                    del self._usage_counts[k]
            else:
                self._usage_counts.clear()


default_student_limiter = StudentDailyQuestionLimiter(default_limit=getattr(settings, "ASK_AI_DAILY_STUDENT_LIMIT", 15))


def _invoke_groq_llm(llm_func: Callable, prompt: str, sleeper: Callable[[float], None]) -> str:
    """Safely invoke call_groq_llm supporting both legacy 1-arg mock signatures and extended kwargs."""
    try:
        sig = inspect.signature(llm_func)
        params = sig.parameters
        if "sleeper" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return llm_func(prompt, sleeper=sleeper)
    except (ValueError, TypeError):
        pass
    return llm_func(prompt)


def select_source_text(corrected_text: Optional[str], raw_text: Optional[str]) -> Optional[str]:
    """Select transcript text for generation.

    Exact rule: corrected_text MUST be used if it is not None; otherwise raw_text is used.
    Do NOT use truthiness check (e.g. `if corrected_text:`).
    """
    return corrected_text if corrected_text is not None else raw_text


def segment_transcript_into_topics(
    text: Optional[str],
    max_segment_chars: int = 2500,
    min_segment_chars: int = 200,
) -> List[Dict[str, Any]]:
    """Segment transcript text deterministically into logical topic blocks.

    - Handles empty or whitespace-only source text safely (returns []).
    - Produces no empty or whitespace-only segments.
    - Preserves the original text content within segments without silently rewriting or summarizing.
    - Groups text by paragraph/line boundaries while respecting target size windows.
    """
    if text is None or not text.strip():
        return []

    cleaned_text = text.strip()
    if not cleaned_text:
        return []

    # Split into raw paragraphs / lines while preserving non-empty blocks
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\r\n\s*\r\n", cleaned_text) if p.strip()]
    if not paragraphs:
        paragraphs = [cleaned_text]

    segments: List[Dict[str, Any]] = []
    current_chunks: List[str] = []
    current_length = 0

    for para in paragraphs:
        para_len = len(para)
        # If adding this paragraph exceeds max length and we already have content, finalize current segment
        if current_chunks and (current_length + para_len + 1 > max_segment_chars):
            segment_text = "\n\n".join(current_chunks).strip()
            if segment_text:
                segments.append({
                    "segment_index": len(segments),
                    "text": segment_text,
                    "char_count": len(segment_text),
                })
            current_chunks = []
            current_length = 0

        # If a single paragraph is larger than max_segment_chars, split by sentence boundaries
        if para_len > max_segment_chars:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", para) if s.strip()]
            if not sentences:
                sentences = [para]
            for sentence in sentences:
                sent_len = len(sentence)
                if current_chunks and (current_length + sent_len + 1 > max_segment_chars):
                    segment_text = "\n\n".join(current_chunks).strip()
                    if segment_text:
                        segments.append({
                            "segment_index": len(segments),
                            "text": segment_text,
                            "char_count": len(segment_text),
                        })
                    current_chunks = []
                    current_length = 0
                current_chunks.append(sentence)
                current_length += sent_len + 1
        else:
            current_chunks.append(para)
            current_length += para_len + 1

    # Finalize remaining chunks
    if current_chunks:
        segment_text = "\n\n".join(current_chunks).strip()
        if segment_text:
            segments.append({
                "segment_index": len(segments),
                "text": segment_text,
                "char_count": len(segment_text),
            })

    return segments


def build_topic_segment_prompt(segment_text: str, segment_index: int = 0, total_segments: int = 1) -> str:
    """Build a structured prompt for a single topic segment requesting all 4 content types in one JSON response.

    Includes strict anti-hallucination and placeholder rules.
    """
    return f"""You are an expert educational AI assistant. Analyze the following transcript segment (Segment {segment_index + 1} of {total_segments}) and generate structured study materials.

TRANSCRIPT SEGMENT:
\"\"\"
{segment_text}
\"\"\"

MANDATORY INSTRUCTIONS & ANTI-HALLUCINATION RULES:
1. Use ONLY information directly supported by the supplied transcript segment.
2. Do NOT invent facts, extrapolate beyond the text, or introduce outside domain knowledge.
3. If the transcript segment is too short, garbled, ambiguous, or lacks meaningful educational substance, do NOT invent content. Instead, return explicit placeholder/sentinel text for notes_markdown (e.g., "[Insufficient or unclear transcript content for notes generation]") and return empty lists for flashcards, quizzes, and glossary.
4. Output MUST be a single valid JSON object strictly matching the specified JSON schema below.
5. Do NOT include markdown code blocks, conversational commentary, or trailing text outside the JSON object.
6. GLOSSARY EXTRACTION CRITERIA:
   - Extract ONLY genuinely important, subject-specific concepts: technical terminology, algorithms, data structures, named theories, models, frameworks, architectures, protocols, and technical acronyms explained in the segment.
   - Ground all terms and concise definitions strictly in the transcript segment. Do NOT base importance on word frequency alone.
   - EXPLICITLY EXCLUDE:
     * Everyday physical objects or metaphors used as conversational analogies (e.g., 'bulb', 'switch', 'car', 'door') unless the subject itself is electrical wiring or mechanical engineering.
     * Ordinary English vocabulary, conversational words, filler phrases, and generic verbs or adjectives.
     * Common programming keywords without subject context (e.g., bare 'import', 'print', 'return').
     * Words that are not meaningful technical concepts in the subject.

EXPECTED JSON SCHEMA:
{{
  "notes_markdown": "Markdown formatted detailed notes for this segment",
  "flashcards": [
    {{
      "question": "Clear question testing a key concept",
      "answer": "Accurate answer based strictly on the segment"
    }}
  ],
  "quizzes": [
    {{
      "question": "Multiple choice question text",
      "options": ["Option A", "Option B", "Option C", "Option D"],
      "correct_answer": "Option A",
      "explanation": "Brief explanation of why this answer is correct based on the segment"
    }}
  ],
  "glossary": [
    {{
      "term": "Specific technical term, algorithm, model, protocol, or acronym (no everyday analogy words)",
      "definition": "Clear, concise definition as explained in the segment"
    }}
  ]
}}
"""


def parse_and_validate_generation_json(response_text: str) -> Dict[str, Any]:
    """Parse and validate LLM JSON response for a topic segment.

    Raises GenerationParseError if JSON is malformed, missing required keys, or contains invalid structures.
    """
    if not response_text or not response_text.strip():
        raise GenerationParseError("Response text is empty or whitespace only")

    cleaned = response_text.strip()
    # Remove markdown code block fences if present (e.g. ```json ... ```)
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        data = json.loads(cleaned)
    except Exception as e:
        raise GenerationParseError(f"Malformed JSON response: {str(e)}") from e

    if not isinstance(data, dict):
        raise GenerationParseError(f"Expected JSON object (dict), got {type(data).__name__}")

    required_keys = {"notes_markdown", "flashcards", "quizzes", "glossary"}
    missing_keys = required_keys - set(data.keys())
    if missing_keys:
        raise GenerationParseError(f"JSON response missing required keys: {sorted(list(missing_keys))}")

    if not isinstance(data["notes_markdown"], str):
        raise GenerationParseError("Field 'notes_markdown' must be a string")

    if not isinstance(data["flashcards"], list):
        raise GenerationParseError("Field 'flashcards' must be a list")

    for idx, card in enumerate(data["flashcards"]):
        if not isinstance(card, dict) or "question" not in card or "answer" not in card:
            raise GenerationParseError(f"Flashcard at index {idx} must be an object with 'question' and 'answer'")

    if not isinstance(data["quizzes"], list):
        raise GenerationParseError("Field 'quizzes' must be a list")

    for idx, q in enumerate(data["quizzes"]):
        if not isinstance(q, dict) or "question" not in q or "options" not in q or "correct_answer" not in q:
            raise GenerationParseError(f"Quiz item at index {idx} must be an object with 'question', 'options', and 'correct_answer'")

    if not isinstance(data["glossary"], list):
        raise GenerationParseError("Field 'glossary' must be a list")

    for idx, item in enumerate(data["glossary"]):
        if not isinstance(item, dict) or "term" not in item or "definition" not in item:
            raise GenerationParseError(f"Glossary item at index {idx} must be an object with 'term' and 'definition'")

    return data


def call_groq_llm(
    prompt: str,
    system_prompt: Optional[str] = None,
    model: Optional[str] = None,
    max_retries: int = DEFAULT_RATE_LIMIT_RETRIES,
    initial_backoff: float = DEFAULT_RATE_LIMIT_INITIAL_BACKOFF,
    max_wait_seconds: float = DEFAULT_MAX_WAIT_SECONDS,
    sleeper: Callable[[float], None] = time.sleep,
    coordinator: Optional[GroqConcurrencyCoordinator] = None,
    return_usage: bool = False,
) -> Union[str, Tuple[str, Dict[str, Any]]]:
    """Call Groq LLM API with structured prompt using specified or configured model,
    with rate-limit awareness, daily quota protection, concurrency coordination, and backoff retries.
    """
    if coordinator is None:
        coordinator = default_groq_coordinator

    target_model = model or settings.GROQ_LLM_MODEL
    client = transcription_service.get_groq_client()
    sys_content = (
        system_prompt
        if system_prompt is not None
        else (
            "You are a strict educational AI assistant that outputs raw JSON only. "
            "Do NOT include markdown formatting, code block fences (``` or ```json), conversational commentary, "
            "or reasoning tokens. All internal quotes inside string fields must be properly escaped. "
            "Your response MUST begin directly with '{' and end with '}'."
        )
    )
    active_prompt = prompt

    last_error: Optional[Exception] = None
    json_validation_attempts = 0

    for attempt in range(1, max_retries + 1):
        with coordinator.slot(sleeper=sleeper, model=target_model):
            try:
                response = client.chat.completions.create(
                    model=target_model,
                    messages=[
                        {"role": "system", "content": sys_content},
                        {"role": "user", "content": active_prompt},
                    ],
                    temperature=0.2,
                    response_format={"type": "json_object"},
                )
                choice = response.choices[0]
                content = choice.message.content or ""
                usage_info = extract_usage(response, target_model)
                if return_usage:
                    return content, usage_info
                return content
            except Exception as e:
                last_error = e

        # Handle exception outside coordinator slot so we don't hold the mutex during sleep

        # 1. Check if daily quota exceeded error was raised from coordinator
        if isinstance(last_error, DailyQuotaExceededError):
            logger.error(f"Daily quota exceeded in coordinator for '{target_model}': {str(last_error)}")
            raise last_error

        # 2. Check if server-side JSON validation failed (HTTP 400 json_validate_failed)
        if is_json_validation_error(last_error):
            json_validation_attempts += 1
            body = getattr(last_error, "body", {})
            failed_gen = None
            if isinstance(body, dict):
                err_dict = body.get("error", {})
                if isinstance(err_dict, dict):
                    failed_gen = err_dict.get("failed_generation")
                if not failed_gen:
                    failed_gen = body.get("failed_generation")

            logger.warning(
                f"Groq server-side JSON validation failed for '{target_model}' (attempt {attempt}/{max_retries}, "
                f"json_retry {json_validation_attempts}/{MAX_JSON_VALIDATION_RETRIES}). "
                f"Failed generation snippet: {repr(failed_gen)[:200] if failed_gen else 'None'}"
            )
            # Bounded retry: allow at most MAX_JSON_VALIDATION_RETRIES (1) retry with prompt reinforcement
            if json_validation_attempts <= MAX_JSON_VALIDATION_RETRIES and attempt < max_retries:
                sys_content = (
                    "You are a strict educational AI assistant that outputs raw JSON only. "
                    "Do NOT include markdown formatting, code block fences (``` or ```json), conversational commentary, "
                    "or reasoning tokens. All internal quotes inside string fields must be properly escaped. "
                    "Your response MUST begin directly with '{' and end with '}'."
                )
                if not active_prompt.startswith("CRITICAL:"):
                    active_prompt = (
                        "CRITICAL: Output MUST be a single raw JSON object strictly starting with { and ending with }. "
                        f"Absolutely NO markdown code blocks (``` or ```json), commentary, or reasoning tokens.\n\n{active_prompt}"
                    )
                sleeper(1.0)
                continue
            else:
                raise GroqJsonValidationError(
                    f"Groq server-side JSON validation failed for model '{target_model}' ({str(last_error)}). "
                    f"The model output could not be parsed as valid JSON.",
                    failed_generation=failed_gen,
                ) from last_error

        # 3. Check if permanent non-retryable error (auth, 401, 403, 404, bad model, ordinary 400)
        if is_non_retryable_error(last_error):
            logger.error(f"Non-retryable Groq error for '{target_model}' on attempt {attempt}: {str(last_error)}")
            raise GenerationError(f"Non-retryable Groq error: {str(last_error)}") from last_error

        # 4. Check if rate limit error (HTTP 429)
        if is_rate_limit_error(last_error):
            limit_info = classify_rate_limit(last_error)
            retry_delay = limit_info.get("retry_delay")
            is_daily = limit_info.get("is_daily") or (
                retry_delay is not None and retry_delay > MAX_TRANSIENT_RETRY_WAIT_SECONDS
            )

            # Daily Quota (TPD / RPD) exhaustion
            if is_daily:
                metric = limit_info.get("metric", "TPD")
                limit_val = limit_info.get("limit")
                used_val = limit_info.get("used")
                effective_delay = retry_delay if retry_delay is not None else 86400.0
                coordinator.record_daily_quota_exhaustion(
                    delay_seconds=effective_delay,
                    metric=metric,
                    limit=limit_val,
                    used=used_val,
                    model=target_model,
                )
                duration_str = format_duration(effective_delay)
                limit_str = f" Limit: {limit_val:,}." if limit_val else ""
                used_str = f" Used: {used_val:,}." if used_val else ""
                logger.error(
                    f"Groq daily quota ({metric}) exhausted for model '{target_model}'.{limit_str}{used_str} "
                    f"Provider reset in approximately {duration_str}. Aborting retries to free worker."
                )
                raise DailyQuotaExceededError(
                    f"AI provider daily token quota ({metric}) exceeded for '{target_model}'.{limit_str}{used_str} "
                    f"Daily quota resets in approximately {duration_str}. Please try again after the reset.",
                    retry_delay_seconds=effective_delay,
                    metric=metric,
                    limit=limit_val,
                    used=used_val,
                )

            # Transient (TPM / RPM) rate limit: wait and retry
            wait_time = compute_backoff_delay(
                attempt=attempt,
                retry_delay=retry_delay,
                initial_backoff=initial_backoff,
                max_wait=max_wait_seconds,
            )
            coordinator.record_rate_limit(retry_delay if retry_delay is not None else wait_time)
            logger.warning(
                f"Groq temporary rate limit (TPM) exceeded for '{target_model}' (attempt {attempt}/{max_retries}). "
                f"Provider delay: {retry_delay}s. Backing off for {wait_time:.2f}s before retry. "
                f"Error: {str(last_error)}"
            )
            if attempt < max_retries:
                sleeper(wait_time)
                coordinator.mark_cooldown_completed()
                continue
            else:
                coordinator.mark_cooldown_completed()
                raise RateLimitExceededError(
                    f"Groq rate limit retries exhausted after {max_retries} attempts: {str(last_error)}"
                ) from last_error

        # 5. Other transient error (5xx, connection timeout)
        if attempt < max_retries:
            wait_time = compute_backoff_delay(
                attempt=attempt,
                retry_delay=None,
                initial_backoff=initial_backoff,
                max_wait=max_wait_seconds,
            )
            logger.warning(
                f"Transient Groq error for '{target_model}' on attempt {attempt}/{max_retries}: {str(last_error)}. "
                f"Retrying in {wait_time:.2f}s..."
            )
            sleeper(wait_time)
            continue
        else:
            raise GenerationError(
                f"Groq LLM completion call for '{target_model}' failed after {max_retries} attempts: {str(last_error)}"
            ) from last_error

    raise GenerationError(f"Groq LLM completion call failed for '{target_model}': {str(last_error)}")


def call_groq_llm_with_fallback(
    prompt: str,
    system_prompt: Optional[str] = None,
    models: Optional[List[str]] = None,
    max_retries_per_model: int = 2,
    initial_backoff: float = DEFAULT_RATE_LIMIT_INITIAL_BACKOFF,
    max_wait_seconds: float = DEFAULT_MAX_WAIT_SECONDS,
    sleeper: Callable[[float], None] = time.sleep,
    coordinator: Optional[GroqConcurrencyCoordinator] = None,
    circuit_breaker: Optional[ModelCircuitBreaker] = None,
    validate_fn: Optional[Callable[[str], Any]] = None,
    llm_caller: Optional[Callable] = None,
) -> Tuple[str, str, Dict[str, Any], Any]:
    """Execute structured LLM generation with ordered candidate model fallback,
    per-model circuit breaking, schema validation escalation, and token usage tracking.

    Returns:
        (response_content, model_used, usage_dict, parsed_data)
    """
    coord = coordinator or default_groq_coordinator
    cb = circuit_breaker or default_circuit_breaker
    import sys
    current_mod = sys.modules.get("app.services.generation_service") or sys.modules.get(__name__)
    caller = llm_caller or (getattr(current_mod, "call_groq_llm", call_groq_llm) if current_mod else call_groq_llm)

    candidate_models = models or settings.llm_fallback_models
    if not candidate_models:
        candidate_models = [settings.GROQ_LLM_MODEL]

    attempted_errors: List[Tuple[str, str]] = []

    for cand_model in candidate_models:
        # 1. Circuit breaker availability pre-check
        if not cb.is_available(cand_model):
            rem = cb.get_remaining_cooldown(cand_model)
            reason = cb.get_trip_reason(cand_model) or "circuit breaker open"
            logger.warning(
                f"Fallback: skipping model '{cand_model}' ({reason}, {rem:.1f}s cooldown remaining)"
            )
            attempted_errors.append((cand_model, f"Skipped: {reason} ({rem:.1f}s remaining)"))
            continue

        # 2. Coordinator daily quota pre-check
        try:
            coord.check_daily_quota(model=cand_model)
        except DailyQuotaExceededError as dqe:
            cb.release_probe(cand_model)
            logger.warning(
                f"Fallback: skipping model '{cand_model}' due to coordinator daily quota: {str(dqe)}"
            )
            attempted_errors.append((cand_model, f"Daily quota exhausted: {str(dqe)}"))
            continue

        # 3. Model invocation with bounded retry
        logger.info(f"Fallback: attempting generation with candidate model '{cand_model}'")
        raw_res = None
        content = ""
        usage_info: Dict[str, Any] = {
            "model": cand_model,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
        }

        model_succeeded = False
        parsed_data = None

        try:
            for model_attempt in range(1, max_retries_per_model + 1):
                try:
                    # Build keyword arguments compatible with caller's signature
                    kwargs: Dict[str, Any] = {}
                    try:
                        sig = inspect.signature(caller)
                        params = sig.parameters
                        has_var = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
                        if "system_prompt" in params or has_var:
                            kwargs["system_prompt"] = system_prompt
                        if "model" in params or has_var:
                            kwargs["model"] = cand_model
                        if "max_retries" in params or has_var:
                            kwargs["max_retries"] = max_retries_per_model
                        if "initial_backoff" in params or has_var:
                            kwargs["initial_backoff"] = initial_backoff
                        if "max_wait_seconds" in params or has_var:
                            kwargs["max_wait_seconds"] = max_wait_seconds
                        if "sleeper" in params or has_var:
                            kwargs["sleeper"] = sleeper
                        if "coordinator" in params or has_var:
                            kwargs["coordinator"] = coord
                        if "return_usage" in params or has_var:
                            kwargs["return_usage"] = True
                    except (ValueError, TypeError):
                        pass

                    raw_res = caller(prompt, **kwargs)

                    if isinstance(raw_res, tuple) and len(raw_res) == 2:
                        content, usage_info = raw_res
                    else:
                        content = str(raw_res)
                        usage_info = extract_usage(None, cand_model)

                    # Schema validation if validator provided
                    if validate_fn is not None:
                        parsed_data = validate_fn(content)

                    model_succeeded = True
                    break

                except Exception as e:
                    # Check for permanent authentication or configuration error
                    status_code = getattr(e, "status_code", None)
                    msg = str(e).lower()
                    is_auth = (
                        status_code in (401, 403)
                        or "invalid_api_key" in msg
                        or "authentication failed" in msg
                        or "invalid api key" in msg
                        or "permission_denied" in msg
                    )
                    if is_auth:
                        logger.error(
                            f"Permanent authentication error encountered with model '{cand_model}': {str(e)}"
                        )
                        cb.record_failure(cand_model, e)
                        raise NonRetryableGenerationError(
                            f"Permanent AI provider authentication failure: {str(e)}"
                        ) from e

                    # Model not found or unsupported on provider (HTTP 404, NotFoundError)
                    is_not_found = (
                        status_code == 404
                        or "not_found" in msg
                        or "model not found" in msg
                        or "does not exist" in msg
                        or "decommissioned" in msg
                    )
                    if is_not_found:
                        cb.record_failure(cand_model, e, cooldown_seconds=300.0)
                        logger.warning(
                            f"Candidate model '{cand_model}' not found / unavailable on Groq Cloud: {str(e)}. "
                            f"Failing over to next model in fallback chain."
                        )
                        attempted_errors.append((cand_model, f"Model not found: {str(e)}"))
                        break  # Failover immediately, no retry on 404

                    # Daily Quota (TPD / RPD) error -> immediate failover
                    if isinstance(e, DailyQuotaExceededError):
                        delay = getattr(e, "retry_delay_seconds", None) or 86400.0
                        cb.record_rate_limit(cand_model, delay_seconds=delay, is_daily=True)
                        logger.warning(
                            f"Candidate model '{cand_model}' daily quota exhausted: {str(e)}. "
                            f"Failing over to next model in fallback chain."
                        )
                        attempted_errors.append((cand_model, f"Daily quota: {str(e)}"))
                        break  # Failover immediately

                    # Rate limit error (HTTP 429)
                    if is_rate_limit_error(e):
                        limit_info = classify_rate_limit(e)
                        is_daily = limit_info.get("is_daily")
                        delay = limit_info.get("retry_delay")
                        if is_daily or (delay is not None and delay > MAX_TRANSIENT_RETRY_WAIT_SECONDS):
                            cb.record_rate_limit(cand_model, delay_seconds=delay or 86400.0, is_daily=True, details=limit_info)
                            logger.warning(
                                f"Candidate model '{cand_model}' daily quota reached: {str(e)}. "
                                f"Failing over to next candidate model."
                            )
                            attempted_errors.append((cand_model, f"Daily quota: {str(e)}"))
                            break

                        # Transient TPM rate limit: bounded retry on same model
                        if model_attempt < max_retries_per_model:
                            wait_time = compute_backoff_delay(
                                attempt=model_attempt,
                                retry_delay=delay,
                                initial_backoff=initial_backoff,
                                max_wait=max_wait_seconds,
                            )
                            logger.info(
                                f"Model '{cand_model}' TPM rate limit on attempt {model_attempt}/{max_retries_per_model}. "
                                f"Waiting {wait_time:.2f}s before retry..."
                            )
                            sleeper(wait_time)
                            continue
                        else:
                            cb.record_rate_limit(cand_model, delay_seconds=delay or 60.0, is_daily=False, details=limit_info)
                            logger.warning(
                                f"Candidate model '{cand_model}' rate limit retries exhausted: {str(e)}. "
                                f"Failing over to next candidate model."
                            )
                            attempted_errors.append((cand_model, f"Rate limit exhausted: {str(e)}"))
                            break

                    # Server-side JSON validation failure or client-side GenerationParseError
                    if is_json_validation_error(e) or isinstance(e, (GroqJsonValidationError, GenerationParseError)):
                        cb.record_failure(cand_model, e)
                        logger.warning(
                            f"Candidate model '{cand_model}' JSON validation failed: {str(e)}. "
                            f"Escalating to next candidate model."
                        )
                        attempted_errors.append((cand_model, f"JSON validation failure: {str(e)}"))
                        break

                    # Other transient errors
                    if model_attempt < max_retries_per_model:
                        wait_time = compute_backoff_delay(
                            attempt=model_attempt,
                            retry_delay=None,
                            initial_backoff=initial_backoff,
                            max_wait=max_wait_seconds,
                        )
                        sleeper(wait_time)
                        continue
                    else:
                        cb.record_failure(cand_model, e)
                        logger.warning(
                            f"Candidate model '{cand_model}' retries exhausted: {str(e)}. "
                            f"Failing over to next candidate model."
                        )
                        attempted_errors.append((cand_model, str(e)))
                        break
        finally:
            if not model_succeeded:
                cb.release_probe(cand_model)

        if model_succeeded:
            cb.record_success(cand_model)
            logger.info(
                f"Successfully generated content using model '{cand_model}' (tokens: {usage_info.get('total_tokens', 'N/A')})"
            )
            return content, cand_model, usage_info, parsed_data

    # All candidate models exhausted
    details_str = "; ".join([f"[{m}: {err}]" for m, err in attempted_errors])
    raise GenerationError(
        f"All candidate LLM models in fallback chain ({candidate_models}) failed: {details_str}"
    )


ASK_AI_SYSTEM_PROMPT = (
    "You are a strict, lecture-specific educational AI assistant. "
    "You answer questions strictly and solely using the provided lecture transcript. "
    "You must never invent facts, extrapolate beyond what is stated, or use outside domain knowledge. "
    "If the transcript does not contain enough information to answer the question, "
    "state clearly that the lecture transcript does not contain enough information to answer this question. "
    "Always output valid JSON strictly as instructed."
)


def build_ask_ai_prompt(transcript_text: str, question: str) -> str:
    """Build a structured prompt grounding student Ask AI question strictly in transcript text."""
    return f"""You are an educational AI assistant helping a student understand a lecture.

LECTURE TRANSCRIPT:
\"\"\"
{transcript_text}
\"\"\"

STUDENT QUESTION:
\"\"\"
{question}
\"\"\"

MANDATORY INSTRUCTIONS & GROUNDING RULES:
1. Answer the student's question accurately using ONLY the information directly provided in the LECTURE TRANSCRIPT above.
2. If the question cannot be answered from the transcript, or if the transcript does not contain enough information, state clearly: "The lecture transcript does not contain enough information to answer this question."
3. Do NOT invent facts, extrapolate beyond what is stated, or use outside domain or general knowledge as a substitute.
4. Output MUST be a single valid JSON object strictly matching the following schema:
{{
  "answer": "Your detailed answer here based strictly on the transcript."
}}
"""


def chunk_transcript_text(
    text: str,
    max_chunk_chars: int = 800,
    overlap_chars: int = 100,
) -> List[str]:
    """Segment continuous transcript text into bounded, overlapping chunks with sentence-boundary awareness.
    Guarantees no single chunk exceeds max_chunk_chars (unless an individual word is longer).
    """
    cleaned = text.strip()
    if not cleaned:
        return []

    # If text has multiple paragraphs, preserve discrete paragraphs as logical chunks
    raw_paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    if len(raw_paragraphs) > 1:
        chunks = []
        for p in raw_paragraphs:
            if len(p) <= max_chunk_chars:
                chunks.append(p)
            else:
                chunks.extend(chunk_transcript_text(p, max_chunk_chars=max_chunk_chars, overlap_chars=overlap_chars))
        return chunks

    if len(cleaned) <= max_chunk_chars:
        return [cleaned]

    raw_sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    chunks: List[str] = []
    current_sentences: List[str] = []
    current_len = 0

    for sent in raw_sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) > max_chunk_chars:
            if current_sentences:
                chunks.append(" ".join(current_sentences))
                current_sentences = []
                current_len = 0
            for i in range(0, len(sent), max_chunk_chars - overlap_chars):
                sub_slice = sent[i : i + max_chunk_chars].strip()
                if sub_slice:
                    chunks.append(sub_slice)
            continue

        if current_len + len(sent) + (1 if current_sentences else 0) > max_chunk_chars:
            if current_sentences:
                chunks.append(" ".join(current_sentences))
            overlap_sentences = []
            overlap_len = 0
            for s in reversed(current_sentences):
                if overlap_len + len(s) + 1 <= overlap_chars:
                    overlap_sentences.insert(0, s)
                    overlap_len += len(s) + 1
                else:
                    break
            current_sentences = overlap_sentences + [sent]
            current_len = sum(len(s) for s in current_sentences) + len(current_sentences) - 1
        else:
            current_sentences.append(sent)
            current_len += len(sent) + (1 if len(current_sentences) > 1 else 0)

    if current_sentences:
        final_chunk = " ".join(current_sentences).strip()
        if final_chunk and (not chunks or final_chunk != chunks[-1]):
            chunks.append(final_chunk)

    return chunks


def _keyword_overlap_score(
    cleaned_q: str,
    chunks: List[str],
    min_overlap_ratio: float = 0.20,
) -> List[str]:
    """Score text chunks against question keywords with stop-word filtering and length normalization."""
    stop_words = {
        "what", "is", "the", "a", "an", "how", "why", "in", "to", "of", "and",
        "or", "for", "on", "with", "explain", "describe", "can", "you", "tell",
        "me", "about", "are", "do", "does", "did", "was", "were", "be", "been"
    }
    q_words = set(re.findall(r"\w+", cleaned_q.lower())) - stop_words
    if not q_words:
        return []
    keyword_scored = []
    for ch in chunks:
        ch_words = set(re.findall(r"\w+", ch.lower()))
        overlap = len(q_words & ch_words)
        if overlap > 0:
            score = overlap / max(1, len(q_words))
            keyword_scored.append((score, ch))
    if not keyword_scored:
        return []
    keyword_scored.sort(key=lambda x: x[0], reverse=True)
    return [ch for score, ch in keyword_scored if score >= min_overlap_ratio]


def retrieve_relevant_lecture_chunks(
    db: Optional[Session] = None,
    lecture_id: Optional[int] = None,
    question: str = "",
    max_chunks: int = 3,
    min_similarity: float = 0.20,
    transcript: Optional[Transcript] = None,
    source_text: Optional[str] = None,
    max_context_chars: int = 4000,
    enable_embeddings: Optional[bool] = None,
) -> List[str]:
    """Retrieve relevant chunks of content specifically for this lecture and question.
    When embeddings are enabled (ENABLE_NOTE_EMBEDDINGS=True), searches NoteEmbedding records
    or computes embedding cosine similarity on transcript chunks.
    When embeddings are disabled (ENABLE_NOTE_EMBEDDINGS=False, pilot default), skips heavy model
    downloads/calculations and uses keyword overlap retrieval directly.
    Guarantees isolation: only chunks belonging to this lecture_id are queried.
    Enforces maximum context size (max_context_chars) and relevance threshold.
    """
    cleaned_q = question.strip()
    if not cleaned_q:
        return []

    use_embeddings = (
        getattr(settings, "ENABLE_NOTE_EMBEDDINGS", False)
        if enable_embeddings is None
        else enable_embeddings
    )

    if use_embeddings:
        # 1. Query NoteEmbedding records strictly for this lecture_id (if db session provided)
        if db is not None and lecture_id is not None:
            note_records = (
                db.query(NoteEmbedding)
                .filter(NoteEmbedding.lecture_id == lecture_id)
                .all()
            )

            if note_records:
                try:
                    query_vec = embedding_service.generate_query_embedding(cleaned_q)
                    scored: List[Tuple[float, str]] = []
                    for rec in note_records:
                        score = search_service.cosine_similarity(query_vec, rec.embedding)
                        scored.append((score, rec.chunk_text))

                    scored.sort(key=lambda x: x[0], reverse=True)
                    relevant = [chunk for score, chunk in scored if score >= min_similarity]

                    # Budget-aware selection up to max_chunks and max_context_chars
                    selected: List[str] = []
                    total_chars = 0
                    for ch in relevant[:max_chunks]:
                        if total_chars + len(ch) > max_context_chars:
                            rem = max_context_chars - total_chars
                            if rem >= 100:
                                slice_budget = max(0, rem - 3)
                                truncated = ch[:slice_budget].rsplit(" ", 1)[0] + "..."
                                selected.append(truncated)
                                total_chars += len(truncated)
                            break
                        selected.append(ch)
                        total_chars += len(ch)
                    return selected
                except Exception as e:
                    logger.warning(f"Semantic search on NoteEmbedding failed for lecture {lecture_id}: {str(e)}")
                    return []

        # 2. Fallback: chunk and score transcript if NoteEmbedding not found
        if source_text is None:
            if transcript is None and db is not None and lecture_id is not None:
                transcript = db.query(Transcript).filter(Transcript.lecture_id == lecture_id).first()
            if transcript is not None:
                source_text = select_source_text(transcript.corrected_text, transcript.raw_text)

        if not source_text or not source_text.strip():
            return []

        chunks = chunk_transcript_text(source_text, max_chunk_chars=800, overlap_chars=100)
        if not chunks:
            return []

        scored_chunks: List[Tuple[float, str]] = []

        # Primary fallback scoring: embedding cosine similarity
        try:
            q_vec = embedding_service.generate_query_embedding(cleaned_q)
            chunk_embeddings = embedding_service.generate_embeddings(chunks)
            for ch, emb in zip(chunks, chunk_embeddings):
                sim = search_service.cosine_similarity(q_vec, emb)
                scored_chunks.append((sim, ch))

            scored_chunks.sort(key=lambda x: x[0], reverse=True)
            relevant_chunks = [ch for sim, ch in scored_chunks if sim >= min_similarity]
        except Exception as e:
            logger.warning(f"Embedding scoring on transcript chunks failed: {str(e)}")
            relevant_chunks = []

        # Secondary fallback: keyword overlap scoring if embeddings failed
        if not relevant_chunks and not scored_chunks:
            relevant_chunks = _keyword_overlap_score(cleaned_q, chunks)

        if not relevant_chunks:
            return []

        selected = []
        total_chars = 0
        for ch in relevant_chunks[:max_chunks]:
            if total_chars + len(ch) > max_context_chars:
                rem = max_context_chars - total_chars
                if rem >= 100:
                    slice_budget = max(0, rem - 3)
                    truncated = ch[:slice_budget].rsplit(" ", 1)[0] + "..."
                    selected.append(truncated)
                    total_chars += len(truncated)
                break
            selected.append(ch)
            total_chars += len(ch)

        return selected

    # --------------------------------------------------------------------------
    # Embeddings Disabled (Pilot Mode): Pure Keyword Overlap Retrieval Fallback
    # --------------------------------------------------------------------------
    chunks = []
    # If NoteEmbedding records exist from earlier processing, use their chunk_text
    if db is not None and lecture_id is not None:
        note_records = (
            db.query(NoteEmbedding)
            .filter(NoteEmbedding.lecture_id == lecture_id)
            .all()
        )
        if note_records:
            chunks = [rec.chunk_text for rec in note_records if rec.chunk_text and rec.chunk_text.strip()]

    # If no note records, chunk source transcript
    if not chunks:
        if source_text is None:
            if transcript is None and db is not None and lecture_id is not None:
                transcript = db.query(Transcript).filter(Transcript.lecture_id == lecture_id).first()
            if transcript is not None:
                source_text = select_source_text(transcript.corrected_text, transcript.raw_text)

        if not source_text or not source_text.strip():
            return []

        chunks = chunk_transcript_text(source_text, max_chunk_chars=800, overlap_chars=100)

    if not chunks:
        return []

    relevant_chunks = _keyword_overlap_score(cleaned_q, chunks)
    if not relevant_chunks:
        return []

    selected = []
    total_chars = 0
    for ch in relevant_chunks[:max_chunks]:
        if total_chars + len(ch) > max_context_chars:
            rem = max_context_chars - total_chars
            if rem >= 100:
                slice_budget = max(0, rem - 3)
                truncated = ch[:slice_budget].rsplit(" ", 1)[0] + "..."
                selected.append(truncated)
                total_chars += len(truncated)
            break
        selected.append(ch)
        total_chars += len(ch)

    return selected


def ask_ai_about_lecture(
    transcript: Transcript,
    question: str,
    db: Optional[Session] = None,
    lecture: Optional[Lecture] = None,
    model: Optional[str] = None,
    coordinator: Optional[GroqConcurrencyCoordinator] = None,
) -> str:
    """Ground student question against retrieved lecture chunks and query Groq Ask AI model."""
    source_text = select_source_text(transcript.corrected_text, transcript.raw_text)
    if source_text is None or not source_text.strip():
        raise GenerationError("Transcript source text is empty or unavailable")

    lecture_id = getattr(transcript, "lecture_id", None)
    if lecture_id is None and lecture is not None:
        lecture_id = lecture.id

    # Retrieve relevant chunks specifically for this lecture and question
    retrieved_chunks = retrieve_relevant_lecture_chunks(
        db=db,
        lecture_id=lecture_id,
        question=question,
        transcript=transcript,
        source_text=source_text,
    )

    # If no relevant chunks found in lecture content, return clear message without calling LLM
    if not retrieved_chunks:
        return "The lecture does not contain enough relevant information to answer this question. Please ask a question related to the lecture content."

    retrieved_context = "\n\n---\n\n".join(retrieved_chunks)
    prompt = build_ask_ai_prompt(retrieved_context, question.strip())

    target_model = model or getattr(settings, "GROQ_ASK_AI_MODEL", "openai/gpt-oss-20b")
    coord = coordinator or default_ask_ai_coordinator

    import sys
    current_mod = sys.modules.get("app.services.generation_service") or sys.modules.get(__name__)
    caller = getattr(current_mod, "call_groq_llm", call_groq_llm) if current_mod else call_groq_llm

    try:
        response_text = caller(
            prompt,
            system_prompt=ASK_AI_SYSTEM_PROMPT,
            model=target_model,
            coordinator=coord,
        )
    except Exception as e:
        logger.error(f"Ask AI LLM call failed with model '{target_model}': {str(e)}")
        raise GenerationError(f"Ask AI generation failed: {str(e)}") from e

    if not response_text or not str(response_text).strip():
        raise GenerationError("LLM returned an empty response")

    cleaned = str(response_text).strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    # Attempt 1: Direct JSON parsing
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            for key in ("answer", "response", "text", "content"):
                if key in data and isinstance(data[key], str) and data[key].strip():
                    return data[key].strip()
    except Exception:
        pass

    # Attempt 2: Regex extraction of embedded JSON block
    try:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                for key in ("answer", "response", "text", "content"):
                    if key in data and isinstance(data[key], str) and data[key].strip():
                        return data[key].strip()
    except Exception:
        pass

    # Attempt 3: If response is non-empty string and not a malformed raw JSON delimiter, return cleaned
    if cleaned and not (cleaned.startswith("{") and cleaned.endswith("}")):
        return cleaned

    raise GenerationError("Failed to extract valid answer from LLM response")


def process_lecture_generation(
    db: Session,
    lecture_id: int,
    max_retries: int = MAX_GENERATION_RETRIES,
    backoff_seconds: float = INITIAL_BACKOFF_SECONDS,
    inter_segment_delay: Optional[float] = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> Lecture:
    """Orchestrate multi-segment LLM content generation and atomic persistence for a lecture."""
    from app.services.job_service import default_job_coordinator
    with default_job_coordinator.acquire_generation_gate(lecture_id):
        if not getattr(db, "is_active", True):
            from app.db.session import SessionLocal
            db = SessionLocal()

        # When backoff_seconds is 0.0 (typically in tests), default pacing to 0.0 unless explicitly specified
        effective_pacing = inter_segment_delay if inter_segment_delay is not None else (
            DEFAULT_INTER_SEGMENT_DELAY if backoff_seconds > 0 else 0.0
        )

        lecture = db.query(Lecture).filter(Lecture.id == lecture_id).first()
        if not lecture:
            raise GenerationError(f"Lecture with ID {lecture_id} not found")

        # Precondition: generation allowed only when Lecture.status is 'uploaded', 'generation_failed', or 'processing_generation'
        if lecture.status in ("draft", "broadcast"):
            raise GenerationError(f"Generation not allowed for lecture {lecture_id} in status '{lecture.status}'")

        # Mark status as processing_generation if not already set
        if lecture.status != "processing_generation":
            lecture.status = "processing_generation"
            lecture.generation_error_message = None
            if lecture.transcript:
                lecture.transcript.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(lecture)

        transcript = db.query(Transcript).filter(Transcript.lecture_id == lecture_id).first()
        if not transcript or transcript.status != "completed":
            raise GenerationError(f"Transcript is missing or not completed for lecture {lecture_id}")

        # Select source text using exact rule
        source_text = select_source_text(transcript.corrected_text, transcript.raw_text)
        if source_text is None or not source_text.strip():
            raise GenerationError(f"No usable transcript source text available for lecture {lecture_id}")

        # Segment source text deterministically
        segments = segment_transcript_into_topics(source_text)
        if not segments:
            raise GenerationError(f"Failed to segment transcript text into topics for lecture {lecture_id}")

        # In-memory accumulators
        notes_parts: List[str] = []
        all_flashcards: List[Dict[str, str]] = []
        all_quizzes: List[Dict[str, Any]] = []
        all_glossary: List[Dict[str, str]] = []

        try:
            # Pre-check daily quota before any expensive processing
            default_groq_coordinator.check_daily_quota()

            models_used_list: List[str] = []
            total_segments = len(segments)
            for idx, seg in enumerate(segments):
                # Inter-segment request pacing between successive segments
                if idx > 0 and effective_pacing > 0:
                    logger.info(
                        f"Pacing generation: waiting {effective_pacing:.2f}s before segment {idx + 1}/{total_segments}"
                    )
                    sleeper(effective_pacing)

                prompt = build_topic_segment_prompt(seg["text"], segment_index=idx, total_segments=total_segments)

                try:
                    response_text, model_used, usage_dict, parsed_data = call_groq_llm_with_fallback(
                        prompt=prompt,
                        sleeper=sleeper,
                        coordinator=default_groq_coordinator,
                        circuit_breaker=default_circuit_breaker,
                        validate_fn=parse_and_validate_generation_json,

                    )
                except Exception as e:
                    logger.error(f"Fallback generation failed for segment {idx + 1}/{total_segments}: {str(e)}")
                    raise GenerationError(
                        f"Generation failed for segment {idx + 1}/{total_segments} after attempting fallback models: {str(e)}"
                    ) from e

                # Record token usage per provider call
                default_usage_tracker.record_call_usage(
                    lecture_id=lecture.id,
                    model=model_used,
                    usage_dict=usage_dict,
                    segment_index=idx,
                )
                models_used_list.append(model_used)

                # Collect results in memory
                if parsed_data.get("notes_markdown", "").strip():
                    notes_parts.append(parsed_data["notes_markdown"].strip())

                all_flashcards.extend(parsed_data.get("flashcards", []))
                all_quizzes.extend(parsed_data.get("quizzes", []))
                all_glossary.extend(parsed_data.get("glossary", []))

                # Heartbeat: update transcript.updated_at after each topic segment finishes
                if transcript:
                    transcript.updated_at = func.now()
                    db.commit()

            # ALL segments succeeded! Perform single atomic DB transaction
            # Clear pre-existing generated items for repeat generation support
            db.query(Note).filter(Note.lecture_id == lecture.id).delete(synchronize_session="fetch")
            db.query(Flashcard).filter(Flashcard.lecture_id == lecture.id).delete(synchronize_session="fetch")
            db.query(Quiz).filter(Quiz.lecture_id == lecture.id).delete(synchronize_session="fetch")
            db.query(Glossary).filter(Glossary.lecture_id == lecture.id).delete(synchronize_session="fetch")
            db.query(NoteEmbedding).filter(NoteEmbedding.lecture_id == lecture.id).delete(synchronize_session="fetch")
            db.flush()

            # Construct single Note row (summary generation retired; persist empty string for NOT NULL compatibility)
            combined_notes = "\n\n---\n\n".join(notes_parts) if notes_parts else "No notes generated."
            note_obj = Note(
                lecture_id=lecture.id,
                markdown_content=combined_notes,
                summary_text="",
            )
            db.add(note_obj)

            # Construct Flashcard rows
            for card in all_flashcards:
                fc_obj = Flashcard(
                    lecture_id=lecture.id,
                    question=card["question"],
                    answer=card["answer"],
                )
                db.add(fc_obj)

            # Construct Quiz rows
            for q in all_quizzes:
                options_val = q["options"]
                options_str = json.dumps(options_val) if isinstance(options_val, list) else str(options_val)
                quiz_obj = Quiz(
                    lecture_id=lecture.id,
                    question=q["question"],
                    options_json=options_str,
                    correct_answer=q["correct_answer"],
                    explanation=q.get("explanation"),
                )
                db.add(quiz_obj)

            # Construct Glossary rows
            for item in all_glossary:
                g_obj = Glossary(
                    lecture_id=lecture.id,
                    term=item["term"],
                    definition=item["definition"],
                )
                db.add(g_obj)

            # 1. Auto-Glossary Accumulation into subject_glossary
            subject_glossary_service.upsert_subject_glossary_terms(db, lecture.subject_id, all_glossary)

            # 2. Generate Note Embeddings for Semantic Search (guarded by ENABLE_NOTE_EMBEDDINGS)
            if getattr(settings, "ENABLE_NOTE_EMBEDDINGS", False):
                chunks_to_embed = notes_parts if notes_parts else [combined_notes]
                search_service.create_note_embeddings_for_lecture(db, lecture.id, lecture.subject_id, chunks_to_embed)
            else:
                logger.info(
                    f"Skipping note embedding generation for lecture {lecture.id} (ENABLE_NOTE_EMBEDDINGS=False)"
                )

            # 3. Extract Concept Edges for Knowledge Graph
            concept_extraction_service.extract_and_save_concept_edges(
                db, lecture.id, lecture.subject_id, all_glossary, combined_notes
            )

            # Attach runtime model identifier and token usage tracking
            primary_model = models_used_list[-1] if models_used_list else settings.GROQ_LLM_MODEL
            lecture_usage = default_usage_tracker.get_lecture_usage(lecture.id)
            lecture.model_used = primary_model
            lecture.token_usage = lecture_usage

            # Update Lecture status to draft & clear error message
            lecture.status = "draft"
            lecture.generation_error_message = None

            db.commit()
            db.refresh(lecture)
            logger.info(
                f"Lecture {lecture.id} generation completed successfully. "
                f"Model used: '{primary_model}'. Total tokens: {lecture_usage.get('total_tokens') if lecture_usage else 'N/A'}"
            )
            return lecture

        except Exception as e:
            db.rollback()
            # Ensure failure state update persists separately without leaving partial rows
            lecture = db.query(Lecture).filter(Lecture.id == lecture_id).first()
            if lecture:
                lecture.status = "generation_failed"
                # Format clean, differentiated user-facing error message
                cause = e.__cause__ if e.__cause__ else e
                if isinstance(cause, DailyQuotaExceededError) or isinstance(e, DailyQuotaExceededError):
                    c = cause if isinstance(cause, DailyQuotaExceededError) else e
                    metric_name = getattr(c, "metric", "TPD") or "TPD"
                    limit_val = getattr(c, "limit", None)
                    remaining_dur = format_duration(getattr(c, "retry_delay_seconds", None))
                    limit_str = f" (Limit: {limit_val:,})" if limit_val else ""
                    lecture.generation_error_message = (
                        f"AI provider daily token quota exceeded{limit_str}. "
                        f"Daily quota resets in approximately {remaining_dur}. "
                        f"Please try again after the reset."
                    )
                elif is_rate_limit_error(cause) or is_rate_limit_error(e):
                    limit_info = classify_rate_limit(cause)
                    if limit_info.get("is_daily") or (
                        limit_info.get("retry_delay") and limit_info["retry_delay"] > MAX_TRANSIENT_RETRY_WAIT_SECONDS
                    ):
                        metric_name = limit_info.get("metric", "TPD")
                        limit_val = limit_info.get("limit")
                        remaining_dur = format_duration(limit_info.get("retry_delay"))
                        limit_str = f" (Limit: {limit_val:,})" if limit_val else ""
                        lecture.generation_error_message = (
                            f"AI provider daily token quota exceeded{limit_str}. "
                            f"Daily quota resets in approximately {remaining_dur}. "
                            f"Please try again after the reset."
                        )
                    else:
                        lecture.generation_error_message = (
                            f"AI provider temporary rate limit exceeded ({str(cause)}). "
                            f"Please wait a moment and retry."
                        )
                elif isinstance(cause, GroqJsonValidationError) or isinstance(e, GroqJsonValidationError) or is_json_validation_error(cause):
                    c = cause if isinstance(cause, GroqJsonValidationError) else e
                    lecture.generation_error_message = (
                        f"AI model response failed JSON schema validation: {str(c)}. "
                        f"Please retry generation."
                    )
                elif "invalid api key" in str(cause).lower() or "invalid api key" in str(e).lower() or "authentication failure" in str(cause).lower():
                    lecture.generation_error_message = str(cause) if "invalid api key" in str(cause).lower() else str(e)
                else:
                    lecture.generation_error_message = str(e)
                db.commit()

            raise GenerationError(f"Generation orchestration failed for lecture {lecture_id}: {str(e)}") from e
