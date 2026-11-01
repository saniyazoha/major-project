import contextlib
from enum import Enum
import inspect
import json
import logging
import random
import re
import threading
import time
from typing import Optional, List, Dict, Any, Callable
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
    """Coordinates Groq LLM calls across concurrent threads to prevent TPM quota exhaustion
    and coordinates daily quota (TPD) exhaustion across all generation requests."""

    def __init__(self, min_interval_seconds: float = 1.0):
        self._lock = threading.Lock()
        self._request_mutex = threading.Lock()
        self._cooldown_until: float = 0.0
        self._daily_quota_cooldown_until: float = 0.0
        self._daily_quota_details: Optional[Dict[str, Any]] = None
        self._last_request_time: float = 0.0
        self._min_interval_seconds: float = min_interval_seconds

    def check_daily_quota(self) -> None:
        """Fast pre-check to reject requests immediately if daily quota is currently exhausted."""
        with self._lock:
            now = time.monotonic()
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

    @contextlib.contextmanager
    def slot(self, sleeper: Callable[[float], None] = time.sleep):
        """Acquire execution slot respecting cooldown, daily quota, and spacing."""
        # 1. Check daily quota first - immediately raise without waiting on mutex
        self.check_daily_quota()

        with self._request_mutex:
            with self._lock:
                # Double-check daily quota under lock
                now = time.monotonic()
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
    ) -> None:
        """Record a daily quota (TPD/RPD) exhaustion to immediately block all subsequent requests."""
        with self._lock:
            now = time.monotonic()
            cooldown_target = now + delay_seconds
            if cooldown_target > self._daily_quota_cooldown_until:
                self._daily_quota_cooldown_until = cooldown_target
                self._daily_quota_details = {
                    "metric": metric or "TPD",
                    "limit": limit,
                    "used": used,
                    "reset_monotonic": cooldown_target,
                }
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
            self._last_request_time = 0.0


default_groq_coordinator = GroqConcurrencyCoordinator(min_interval_seconds=1.0)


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
  "summary_text": "Concise summary contribution summarizing key points of this segment",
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

    required_keys = {"notes_markdown", "summary_text", "flashcards", "quizzes", "glossary"}
    missing_keys = required_keys - set(data.keys())
    if missing_keys:
        raise GenerationParseError(f"JSON response missing required keys: {sorted(list(missing_keys))}")

    if not isinstance(data["notes_markdown"], str):
        raise GenerationParseError("Field 'notes_markdown' must be a string")

    if not isinstance(data["summary_text"], str):
        raise GenerationParseError("Field 'summary_text' must be a string")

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
    max_retries: int = DEFAULT_RATE_LIMIT_RETRIES,
    initial_backoff: float = DEFAULT_RATE_LIMIT_INITIAL_BACKOFF,
    max_wait_seconds: float = DEFAULT_MAX_WAIT_SECONDS,
    sleeper: Callable[[float], None] = time.sleep,
    coordinator: Optional[GroqConcurrencyCoordinator] = None,
) -> str:
    """Call Groq LLM API with structured prompt using configured model,
    with rate-limit awareness, daily quota protection, concurrency coordination, and backoff retries.
    """
    if coordinator is None:
        coordinator = default_groq_coordinator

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
        with coordinator.slot(sleeper=sleeper):
            try:
                response = client.chat.completions.create(
                    model=settings.GROQ_LLM_MODEL,
                    messages=[
                        {"role": "system", "content": sys_content},
                        {"role": "user", "content": active_prompt},
                    ],
                    temperature=0.2,
                    response_format={"type": "json_object"},
                )
                choice = response.choices[0]
                return choice.message.content or ""
            except Exception as e:
                last_error = e

        # Handle exception outside coordinator slot so we don't hold the mutex during sleep

        # 1. Check if daily quota exceeded error was raised from coordinator
        if isinstance(last_error, DailyQuotaExceededError):
            logger.error(f"Daily quota exceeded in coordinator: {str(last_error)}")
            raise last_error

        # 2. Check if server-side JSON validation failed (HTTP 400 json_validate_failed)
        # Evaluated BEFORE generic non-retryable error check so it receives bounded retry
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
                f"Groq server-side JSON validation failed (attempt {attempt}/{max_retries}, "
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
                    f"Groq server-side JSON validation failed ({str(last_error)}). "
                    f"The model output could not be parsed as valid JSON.",
                    failed_generation=failed_gen,
                ) from last_error

        # 3. Check if permanent non-retryable error (auth, 401, 403, 404, bad model, ordinary 400)
        if is_non_retryable_error(last_error):
            logger.error(f"Non-retryable Groq error on attempt {attempt}: {str(last_error)}")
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
                )
                duration_str = format_duration(effective_delay)
                limit_str = f" Limit: {limit_val:,}." if limit_val else ""
                used_str = f" Used: {used_val:,}." if used_val else ""
                logger.error(
                    f"Groq daily quota ({metric}) exhausted.{limit_str}{used_str} "
                    f"Provider reset in approximately {duration_str}. Aborting retries to free worker."
                )
                raise DailyQuotaExceededError(
                    f"AI provider daily token quota ({metric}) exceeded.{limit_str}{used_str} "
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
                f"Groq temporary rate limit (TPM) exceeded (attempt {attempt}/{max_retries}). "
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
                f"Transient Groq error on attempt {attempt}/{max_retries}: {str(last_error)}. "
                f"Retrying in {wait_time:.2f}s..."
            )
            sleeper(wait_time)
            continue
        else:
            raise GenerationError(
                f"Groq LLM completion call failed after {max_retries} attempts: {str(last_error)}"
            ) from last_error

    raise GenerationError(f"Groq LLM completion call failed: {str(last_error)}")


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


def ask_ai_about_lecture(transcript: Transcript, question: str) -> str:
    """Ground student question against lecture transcript and query Groq LLM."""
    source_text = select_source_text(transcript.corrected_text, transcript.raw_text)
    if source_text is None or not source_text.strip():
        raise GenerationError("Transcript source text is empty or unavailable")

    prompt = build_ask_ai_prompt(source_text.strip(), question.strip())
    response_text = call_groq_llm(prompt, system_prompt=ASK_AI_SYSTEM_PROMPT)

    if not response_text or not response_text.strip():
        raise GenerationError("LLM returned an empty response")

    cleaned = response_text.strip()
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
    # When backoff_seconds is 0.0 (typically in tests), default pacing to 0.0 unless explicitly specified
    effective_pacing = inter_segment_delay if inter_segment_delay is not None else (
        DEFAULT_INTER_SEGMENT_DELAY if backoff_seconds > 0 else 0.0
    )

    lecture = db.query(Lecture).filter(Lecture.id == lecture_id).first()
    if not lecture:
        raise GenerationError(f"Lecture with ID {lecture_id} not found")

    # Precondition: generation allowed only when Lecture.status is 'uploaded' or 'generation_failed'
    if lecture.status in ("draft", "broadcast"):
        raise GenerationError(f"Generation not allowed for lecture {lecture_id} in status '{lecture.status}'")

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
    summary_parts: List[str] = []
    all_flashcards: List[Dict[str, str]] = []
    all_quizzes: List[Dict[str, Any]] = []
    all_glossary: List[Dict[str, str]] = []

    try:
        # Pre-check daily quota before any expensive processing
        default_groq_coordinator.check_daily_quota()

        total_segments = len(segments)
        for idx, seg in enumerate(segments):
            # Check daily quota before each segment
            default_groq_coordinator.check_daily_quota()

            # Inter-segment request pacing between successive segments
            if idx > 0 and effective_pacing > 0:
                logger.info(
                    f"Pacing generation: waiting {effective_pacing:.2f}s before segment {idx + 1}/{total_segments}"
                )
                sleeper(effective_pacing)

            prompt = build_topic_segment_prompt(seg["text"], segment_index=idx, total_segments=total_segments)

            parsed_data = None
            last_exception = None

            for attempt in range(1, max_retries + 1):
                try:
                    response_text = _invoke_groq_llm(call_groq_llm, prompt, sleeper=sleeper)
                    parsed_data = parse_and_validate_generation_json(response_text)
                    last_exception = None
                    break  # Success, break retry loop
                except Exception as e:
                    last_exception = e

                    # Immediately abort on daily quota exhaustion
                    if isinstance(e, DailyQuotaExceededError):
                        logger.error(f"Aborting generation on segment {idx + 1} due to daily quota exhaustion: {str(e)}")
                        break

                    # Immediately abort on JSON validation error (already attempted bounded retry inside call_groq_llm)
                    if isinstance(e, GroqJsonValidationError) or is_json_validation_error(e):
                        logger.error(f"Aborting generation on segment {idx + 1} due to JSON validation failure: {str(e)}")
                        break

                    # Abort immediately if error is non-retryable
                    if is_non_retryable_error(e):
                        logger.error(f"Non-retryable error during segment {idx + 1}: {str(e)}")
                        break

                    # If rate limit error occurred at orchestration level
                    if is_rate_limit_error(e):
                        limit_info = classify_rate_limit(e)
                        retry_delay = limit_info.get("retry_delay")
                        if limit_info.get("is_daily") or (
                            retry_delay is not None and retry_delay > MAX_TRANSIENT_RETRY_WAIT_SECONDS
                        ):
                            logger.error(f"Daily quota rate limit at orchestration level for segment {idx + 1}")
                            break
                        wait_time = compute_backoff_delay(
                            attempt=attempt,
                            retry_delay=retry_delay,
                            initial_backoff=backoff_seconds if backoff_seconds > 0 else DEFAULT_RATE_LIMIT_INITIAL_BACKOFF,
                        )
                        logger.warning(
                            f"Segment {idx + 1} rate limit on attempt {attempt}/{max_retries}. "
                            f"Waiting {wait_time:.2f}s before retry..."
                        )
                        if attempt < max_retries and wait_time > 0:
                            sleeper(wait_time)
                    else:
                        # Malformed JSON or other retryable segment error
                        if attempt < max_retries and backoff_seconds > 0:
                            sleeper(backoff_seconds * attempt)

            if last_exception is not None or parsed_data is None:
                raise GenerationError(
                    f"Generation failed for segment {idx + 1}/{total_segments} after {max_retries} attempts: {str(last_exception)}"
                ) from last_exception

            # Collect results in memory
            if parsed_data.get("notes_markdown", "").strip():
                notes_parts.append(parsed_data["notes_markdown"].strip())

            if parsed_data.get("summary_text", "").strip():
                summary_parts.append(parsed_data["summary_text"].strip())

            all_flashcards.extend(parsed_data.get("flashcards", []))
            all_quizzes.extend(parsed_data.get("quizzes", []))
            all_glossary.extend(parsed_data.get("glossary", []))

        # ALL segments succeeded! Perform single atomic DB transaction
        # Clear pre-existing generated items for repeat generation support
        db.query(Note).filter(Note.lecture_id == lecture.id).delete(synchronize_session="fetch")
        db.query(Flashcard).filter(Flashcard.lecture_id == lecture.id).delete(synchronize_session="fetch")
        db.query(Quiz).filter(Quiz.lecture_id == lecture.id).delete(synchronize_session="fetch")
        db.query(Glossary).filter(Glossary.lecture_id == lecture.id).delete(synchronize_session="fetch")
        db.query(NoteEmbedding).filter(NoteEmbedding.lecture_id == lecture.id).delete(synchronize_session="fetch")
        db.flush()

        # Construct single Note row
        combined_notes = "\n\n---\n\n".join(notes_parts) if notes_parts else "No notes generated."
        combined_summary = "\n\n".join(summary_parts) if summary_parts else "No summary generated."
        note_obj = Note(
            lecture_id=lecture.id,
            markdown_content=combined_notes,
            summary_text=combined_summary,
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

        # 2. Generate Note Embeddings for Semantic Search
        chunks_to_embed = notes_parts if notes_parts else [combined_notes]
        search_service.create_note_embeddings_for_lecture(db, lecture.id, lecture.subject_id, chunks_to_embed)

        # 3. Extract Concept Edges for Knowledge Graph
        concept_extraction_service.extract_and_save_concept_edges(
            db, lecture.id, lecture.subject_id, all_glossary, combined_notes
        )

        # Update Lecture status to draft & clear error message
        lecture.status = "draft"
        lecture.generation_error_message = None

        db.commit()
        db.refresh(lecture)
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
            else:
                lecture.generation_error_message = str(e)
            db.commit()

        raise GenerationError(f"Generation orchestration failed for lecture {lecture_id}: {str(e)}") from e
