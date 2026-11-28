import json
import time
from typing import Optional, Tuple
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.models.subject_glossary import SubjectGlossary
from app.services import storage_service, audio_chunking_service, transcription_service
from app.services.job_service import default_job_coordinator

MAX_CHUNK_RETRIES = 3
INITIAL_BACKOFF_SECONDS = 1.0
MAX_GLOSSARY_PROMPT_CHARS = 800
GLOSSARY_PROMPT_PREFIX = "Glossary terms: "


def score_glossary_term_priority(term: str) -> int:
    """Calculate an acoustic priming priority score for a glossary term.

    Higher score = higher technical specificity / acoustic priming value for Whisper.
    Deterministic: returns an integer score.
    """
    if not term:
        return 0
    t = term.strip()
    words = t.split()
    word_count = len(words)

    # 1. Acronyms & technical codes (e.g. CPU, RAM, PaaS, SaaS, IaaS, FaaS, JVM, OS, IP, VM):
    if 2 <= len(t) <= 6 and t.isupper():
        return 40
    # Mixed-case acronyms/technical portmanteaus (PaaS, SaaS, IaaS, Qubit, JVM, DirectX, NoSQL):
    if len(t) >= 3 and any(c.isupper() for c in t[1:]) and not t.islower() and word_count == 1:
        return 38

    # 2. Multi-word technical concepts (e.g. "Virtual Memory", "Deadlock Prevention", "Supervised Learning"):
    if word_count >= 2:
        caps_count = sum(1 for w in words if w and w[0].isupper())
        return 30 + min(word_count, 4) * 2 + (3 if caps_count >= 2 else 0)

    # 3. Kannada script terms (regional domain vocabulary benefits from Whisper priming):
    if any("\u0C80" <= c <= "\u0CFF" for c in t):
        return 28

    # 4. Capitalized technical single terms (e.g. "Semaphore", "Deadlock", "Dijkstra", "Hypervisor"):
    if len(t) >= 4 and t[0].isupper():
        return 20

    # 5. Generic or lowercase single words (e.g. "server", "input", "switch"):
    return 10


def build_glossary_prompt(terms: list[str], max_chars: int = MAX_GLOSSARY_PROMPT_CHARS) -> Optional[str]:
    """Construct a Whisper vocabulary prompt bounded by max_chars selecting complete terms in order of priority.

    Rules:
    - Prioritizes distinctive, high-specificity technical terms, multi-word concepts, and acronyms over generic words.
    - Preserves deterministic ordering for terms with equal priority scores (stable sort using original index).
    - Guarantees total prompt length never exceeds max_chars (strict 800-char limit).
    - Preserves complete terms (never cuts terms mid-word).
    - Returns None if terms is empty or no complete term fits within max_chars.
    """
    if not terms:
        return None

    cleaned_terms = [t.strip() for t in terms if t and t.strip()]
    if not cleaned_terms:
        return None

    prefix_len = len(GLOSSARY_PROMPT_PREFIX)
    if prefix_len >= max_chars:
        return None

    available_budget = max_chars - prefix_len

    # Score each term while keeping its original index for stable tie-breaking
    scored_terms = []
    for idx, term in enumerate(cleaned_terms):
        score = score_glossary_term_priority(term)
        scored_terms.append((score, idx, term))

    # Sort descending by priority score; ties broken by original index (stable, deterministic)
    scored_terms.sort(key=lambda x: (-x[0], x[1]))

    selected: list[str] = []
    current_len = 0

    for _, _, term in scored_terms:
        separator_cost = 2 if selected else 0  # ", "
        cost = separator_cost + len(term)
        if current_len + cost > available_budget:
            continue
        selected.append(term)
        current_len += cost

    if not selected:
        return None

    return GLOSSARY_PROMPT_PREFIX + ", ".join(selected)


class TranscriptProcessingError(Exception):
    """Custom exception raised when lecture transcription orchestration fails."""
    pass


def process_lecture_transcription(
    db: Session,
    lecture_id: int,
    max_retries: int = MAX_CHUNK_RETRIES,
    backoff_seconds: float = INITIAL_BACKOFF_SECONDS,
) -> Transcript:
    """Orchestrate downloading audio, chunking, Groq translation with retry, timestamp offsetting, and transcript persistence for a lecture."""
    with default_job_coordinator.acquire_transcription_gate(lecture_id):
        if not getattr(db, "is_active", True):
            from app.db.session import SessionLocal
            db = SessionLocal()

        lecture = db.query(Lecture).filter(Lecture.id == lecture_id).first()
        if not lecture:
            raise TranscriptProcessingError(f"Lecture with ID {lecture_id} not found")

        # Get or initialize Transcript record
        transcript = db.query(Transcript).filter(Transcript.lecture_id == lecture.id).first()
        if not transcript:
            transcript = Transcript(
                lecture_id=lecture.id,
                status="uploaded",
            )
            db.add(transcript)
            db.commit()
            db.refresh(transcript)

        # Set status to processing before starting external work
        transcript.status = "processing"
        transcript.error_message = None
        db.commit()

        try:
            # Step 1: Download audio bytes from storage (original audio retained untouched in storage)
            audio_bytes = storage_service.download_lecture_file(lecture.storage_path)

            # Step 1.5: Preprocess audio to 16 kHz mono 32k MP3 for optimal Whisper ASR
            chunk_input_bytes = audio_bytes
            try:
                chunk_input_bytes = audio_chunking_service.preprocess_audio_bytes(
                    file_bytes=audio_bytes,
                    filename=lecture.original_filename,
                )
            except Exception:
                # If preprocessing fails on mock/non-media bytes, proceed with original bytes
                chunk_input_bytes = audio_bytes

            # Step 2: Chunk audio bytes into sequential segments <= 170 seconds
            chunks = audio_chunking_service.chunk_audio_bytes(
                file_bytes=chunk_input_bytes,
                filename=lecture.original_filename
            )

            # Step 3: Retrieve accumulated subject glossary terms to feed into transcription prompt
            glossary_terms = (
                db.query(SubjectGlossary.term)
                .filter(SubjectGlossary.subject_id == lecture.subject_id)
                .order_by(SubjectGlossary.id.asc())
                .all()
            )
            prompt = None
            if glossary_terms:
                terms_list = [t for (t,) in glossary_terms if t and t.strip()]
                prompt = build_glossary_prompt(terms_list, max_chars=MAX_GLOSSARY_PROMPT_CHARS)

            chunk_texts = []
            all_segments = []

            for chunk in chunks:
                chunk_result = None
                last_exception = None

                for attempt in range(1, max_retries + 1):
                    try:
                        if prompt:
                            result = transcription_service.translate_audio_to_english(
                                audio_file=chunk["file_bytes"],
                                filename=chunk["filename"],
                                prompt=prompt,
                            )
                        else:
                            result = transcription_service.translate_audio_to_english(
                                audio_file=chunk["file_bytes"],
                                filename=chunk["filename"],
                            )
                        chunk_result = result
                        last_exception = None
                        break  # Translation succeeded, exit retry loop
                    except Exception as e:
                        last_exception = e
                        if attempt < max_retries and backoff_seconds > 0:
                            time.sleep(backoff_seconds * attempt)

                if last_exception is not None or chunk_result is None:
                    raise TranscriptProcessingError(
                        f"Groq translation failed for chunk {chunk['chunk_index']} after {max_retries} attempts: {str(last_exception)}"
                    )

                # Collect text
                text = chunk_result.get("text", "").strip()
                if text:
                    chunk_texts.append(text)

                # Collect and offset segments
                chunk_start = chunk.get("start_time", 0.0)
                raw_segments = chunk_result.get("segments", [])
                if isinstance(raw_segments, list):
                    for seg in raw_segments:
                        if isinstance(seg, dict):
                            adj_seg = dict(seg)
                            if "start" in adj_seg and isinstance(adj_seg["start"], (int, float)):
                                adj_seg["start"] = round(chunk_start + adj_seg["start"], 3)
                            if "end" in adj_seg and isinstance(adj_seg["end"], (int, float)):
                                adj_seg["end"] = round(chunk_start + adj_seg["end"], 3)
                            all_segments.append(adj_seg)

                # Heartbeat: update transcript.updated_at after each chunk finishes
                transcript.updated_at = func.now()
                db.commit()

            # Step 4: Combine text in chunk order and serialize offset segments
            combined_transcript = " ".join(chunk_texts)
            serialized_timestamps = json.dumps(all_segments) if all_segments else None

            # Step 5: Save completed result
            transcript.raw_text = combined_transcript
            transcript.corrected_text = None
            transcript.segment_timestamps_json = serialized_timestamps
            transcript.status = "completed"
            transcript.error_message = None
            db.commit()
            db.refresh(transcript)
            return transcript

        except Exception as e:
            db.rollback()
            # Reload transcript object to update status to failed
            transcript = db.query(Transcript).filter(Transcript.lecture_id == lecture.id).first()
            if transcript:
                transcript.status = "failed"
                transcript.error_message = str(e)
                db.commit()
            raise TranscriptProcessingError(f"Transcription processing failed for lecture {lecture_id}: {str(e)}") from e


def update_corrected_transcript(
    db: Session,
    lecture_id: int,
    corrected_text: str,
) -> Tuple[Optional[Transcript], Optional[str]]:
    """Update corrected_text for a completed transcript without mutating raw_text, timestamps, or statuses.

    Returns (transcript, None) on success, or (None, error_code) on failure.
    Possible error codes: "TRANSCRIPT_NOT_FOUND", "TRANSCRIPT_NOT_READY".
    """
    transcript = db.query(Transcript).filter(Transcript.lecture_id == lecture_id).first()
    if not transcript:
        return None, "TRANSCRIPT_NOT_FOUND"

    if transcript.status != "completed":
        return None, "TRANSCRIPT_NOT_READY"

    transcript.corrected_text = corrected_text
    db.commit()
    db.refresh(transcript)
    return transcript, None
