import io
import json
import os
import subprocess
import tempfile
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.db.session import get_db
from app.models.faculty import Faculty
from app.models.subject import Subject
from app.models.batch import Batch
from app.models.lecture import Lecture
from app.models.transcript import Transcript
from app.core.security import create_access_token
from app.services import audio_chunking_service, storage_service, transcript_processing_service
from app.services.audio_chunking_service import (
    AudioChunkingError,
    AudioPreprocessingError,
    preprocess_audio_bytes,
    probe_audio_properties,
    chunk_audio_bytes,
)


from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.db.base import Base

# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def upload_test_setup():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSessionLocal()

    fac = Faculty(
        name="Prof. Audio Safety",
        username="audiosafety",
        email="audiosafety@faculty.com",
        password_hash="mock_hash",
    )
    db_session = session
    db_session.add(fac)
    db_session.commit()
    db_session.refresh(fac)

    sub = Subject(name="Multimedia Systems", faculty_id=fac.id)
    db_session.add(sub)
    db_session.commit()
    db_session.refresh(sub)

    batch = Batch(batchname="2026-A", subject_id=sub.id)
    db_session.add(batch)
    db_session.commit()
    db_session.refresh(batch)

    token = create_access_token({"sub": str(fac.id), "role": "faculty", "user_id": fac.id})

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    yield {
        "client": client,
        "session": db_session,
        "faculty": fac,
        "subject": sub,
        "batch": batch,
        "token": token,
    }

    app.dependency_overrides.clear()


# =============================================================================
# 1. Backend Upload Validation Tests
# =============================================================================

def test_valid_audio_upload_mp3_success(upload_test_setup, monkeypatch):
    """Verify valid MP3 upload succeeds with correct metadata and storage path."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    mock_upload = MagicMock(return_value="lectures/test_uuid.mp3")
    monkeypatch.setattr(storage_service, "upload_lecture_file", mock_upload)

    audio_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x64" + b"\x00" * 100
    file_data = ("lecture.mp3", io.BytesIO(audio_bytes), "audio/mpeg")

    response = client.post(
        "/lectures/upload",
        data={"title": "Valid MP3 Lecture", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Valid MP3 Lecture"
    assert data["original_filename"] == "lecture.mp3"
    assert data["file_size"] == len(audio_bytes)
    assert data["status"] == "uploaded"
    mock_upload.assert_called_once()


def test_valid_audio_upload_wav_success(upload_test_setup, monkeypatch):
    """Verify valid WAV upload succeeds with RIFF WAVE headers."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    mock_upload = MagicMock(return_value="lectures/test_wav.wav")
    monkeypatch.setattr(storage_service, "upload_lecture_file", mock_upload)

    audio_bytes = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00" + b"\x00" * 40
    file_data = ("lecture.wav", io.BytesIO(audio_bytes), "audio/wav")

    response = client.post(
        "/lectures/upload",
        data={"title": "Valid WAV Lecture", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["original_filename"] == "lecture.wav"


def test_valid_audio_upload_m4a_success(upload_test_setup, monkeypatch):
    """Verify valid M4A upload succeeds with ISO BMFF ftyp headers."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    mock_upload = MagicMock(return_value="lectures/test_m4a.m4a")
    monkeypatch.setattr(storage_service, "upload_lecture_file", mock_upload)

    audio_bytes = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00isomiso2" + b"\x00" * 40
    file_data = ("lecture.m4a", io.BytesIO(audio_bytes), "audio/x-m4a")

    response = client.post(
        "/lectures/upload",
        data={"title": "Valid M4A Lecture", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["original_filename"] == "lecture.m4a"


def test_upload_empty_file_rejected(upload_test_setup):
    """Verify 0-byte file is rejected with clear HTTP 400 error."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    file_data = ("empty.mp3", io.BytesIO(b""), "audio/mpeg")
    response = client.post(
        "/lectures/upload",
        data={"title": "Empty File", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_upload_oversized_file_rejected(upload_test_setup, monkeypatch):
    """Verify file exceeding MAX_UPLOAD_SIZE_BYTES is rejected with clear error."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    # Temporarily set max upload size to 1000 bytes for testing
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_BYTES", 1000)

    oversized_bytes = b"ID3" + b"X" * 1500
    file_data = ("large.mp3", io.BytesIO(oversized_bytes), "audio/mpeg")

    response = client.post(
        "/lectures/upload",
        data={"title": "Oversized Lecture", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "exceeds maximum allowed size" in response.json()["detail"]


def test_upload_unsupported_extension_rejected(upload_test_setup):
    """Verify non-audio extension (e.g. .exe, .mp4, .pdf) is rejected."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    file_data = ("malicious.exe", io.BytesIO(b"MZ executable data"), "application/octet-stream")
    response = client.post(
        "/lectures/upload",
        data={"title": "Malicious Executable", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "Invalid audio file type" in response.json()["detail"]


def test_upload_disallowed_content_type_rejected(upload_test_setup):
    """Verify explicit non-audio MIME type is rejected even with audio extension."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    file_data = ("lecture.mp3", io.BytesIO(b"some audio"), "video/mp4")
    response = client.post(
        "/lectures/upload",
        data={"title": "Video pretending to be MP3", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "Invalid audio file type" in response.json()["detail"]


def test_upload_forbidden_executable_magic_bytes_rejected(upload_test_setup):
    """Verify executable disguised with .mp3 extension is rejected by magic bytes."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    fake_mp3_exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff" + b"A" * 100
    file_data = ("lecture.mp3", io.BytesIO(fake_mp3_exe), "audio/mpeg")

    response = client.post(
        "/lectures/upload",
        data={"title": "Disguised EXE", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "Invalid or unsupported audio content" in response.json()["detail"]


def test_upload_forbidden_pdf_signature_rejected(upload_test_setup):
    """Verify PDF disguised with .wav extension is rejected by magic bytes."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    fake_wav_pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n" + b"B" * 100
    file_data = ("lecture.wav", io.BytesIO(fake_wav_pdf), "audio/wav")

    response = client.post(
        "/lectures/upload",
        data={"title": "Disguised PDF", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "Invalid or unsupported audio content" in response.json()["detail"]


def test_backend_validation_independent_of_frontend(upload_test_setup):
    """Direct API validation test verifying no reliance on client checks."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    # Send HTML document as .m4a
    html_bytes = b"<!DOCTYPE html><html><body>Test</body></html>"
    file_data = ("notes.m4a", io.BytesIO(html_bytes), "audio/m4a")

    response = client.post(
        "/lectures/upload",
        data={"title": "HTML File", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    assert "Invalid or unsupported audio content" in response.json()["detail"]


# =============================================================================
# 2. Audio Preprocessing & Chunking Tests
# =============================================================================

def test_audio_preprocessing_converts_to_16khz_mono_mp3(monkeypatch):
    """Verify preprocess_audio_bytes calls ffmpeg with -ac 1 -ar 16000 -c:a libmp3lame -b:a 32k."""
    captured_cmd = []

    def mock_subprocess_run(cmd, *args, **kwargs):
        captured_cmd.extend(cmd)
        output_path = cmd[-1]
        with open(output_path, "wb") as f:
            f.write(b"ID3_fake_16k_mono_mp3_data")
        return MagicMock(returncode=0)

    monkeypatch.setattr(subprocess, "run", mock_subprocess_run)

    raw_audio = b"fake_stereo_44100_audio"
    result_bytes = preprocess_audio_bytes(raw_audio, filename="lecture.wav", target_bitrate="32k")

    assert result_bytes == b"ID3_fake_16k_mono_mp3_data"
    assert "ffmpeg" in captured_cmd[0]
    assert "-ac" in captured_cmd
    assert captured_cmd[captured_cmd.index("-ac") + 1] == "1"
    assert "-ar" in captured_cmd
    assert captured_cmd[captured_cmd.index("-ar") + 1] == "16000"
    assert "-c:a" in captured_cmd
    assert captured_cmd[captured_cmd.index("-c:a") + 1] == "libmp3lame"
    assert "-b:a" in captured_cmd
    assert captured_cmd[captured_cmd.index("-b:a") + 1] == "32k"


def test_audio_preprocessing_cleans_up_temporary_files_on_failure(monkeypatch):
    """Verify that if ffmpeg fails, temporary directories are completely removed."""
    created_dirs = []
    real_mkdtemp = tempfile.mkdtemp

    def tracked_mkdtemp(*args, **kwargs):
        d = real_mkdtemp(*args, **kwargs)
        created_dirs.append(d)
        return d

    monkeypatch.setattr(tempfile, "mkdtemp", tracked_mkdtemp)

    def failing_ffmpeg(cmd, *args, **kwargs):
        raise subprocess.CalledProcessError(returncode=1, cmd=cmd, stderr=b"Conversion error")

    monkeypatch.setattr(subprocess, "run", failing_ffmpeg)

    with pytest.raises(AudioPreprocessingError) as exc_info:
        preprocess_audio_bytes(b"corrupted_audio", filename="lecture.mp3")

    assert "ffmpeg audio preprocessing failed" in str(exc_info.value)
    assert len(created_dirs) == 1
    assert not os.path.exists(created_dirs[0])


def test_audio_preprocessing_empty_bytes_raises_error():
    """Verify empty audio bytes immediately raise AudioPreprocessingError without running ffmpeg."""
    with pytest.raises(AudioPreprocessingError) as exc:
        preprocess_audio_bytes(b"")
    assert "Provided audio bytes are empty" in str(exc.value)


def test_probe_audio_properties_success(monkeypatch):
    """Verify probe_audio_properties parses ffprobe JSON stream metadata correctly."""
    probe_json = json.dumps({
        "streams": [
            {
                "codec_name": "mp3",
                "sample_rate": "16000",
                "channels": 1,
                "bit_rate": "32000"
            }
        ],
        "format": {
            "duration": "145.5"
        }
    })

    def mock_ffprobe(cmd, *args, **kwargs):
        return MagicMock(returncode=0, stdout=probe_json)

    monkeypatch.setattr(subprocess, "run", mock_ffprobe)

    props = probe_audio_properties(b"some_audio_bytes", filename="test.mp3")
    assert props["codec_name"] == "mp3"
    assert props["sample_rate"] == 16000
    assert props["channels"] == 1
    assert props["bit_rate"] == 32000
    assert props["duration"] == 145.5


def test_chunk_audio_bytes_with_preprocess_flag(monkeypatch):
    """Verify chunk_audio_bytes(preprocess=True) calls preprocess_audio_bytes first."""
    preprocess_called = []

    def mock_preprocess(file_bytes, filename, **kwargs):
        preprocess_called.append((filename, len(file_bytes)))
        return b"preprocessed_mp3_data"

    monkeypatch.setattr(audio_chunking_service, "preprocess_audio_bytes", mock_preprocess)
    monkeypatch.setattr(audio_chunking_service, "get_audio_duration_seconds", lambda path: 50.0)

    chunks = chunk_audio_bytes(b"raw_uncompressed_audio", filename="lecture.wav", preprocess=True)
    assert len(preprocess_called) == 1
    assert preprocess_called[0][0] == "lecture.wav"
    assert len(chunks) == 1
    assert chunks[0]["file_bytes"] == b"preprocessed_mp3_data"
    assert chunks[0]["filename"] == "lecture_chunk_0.mp3"


# =============================================================================
# 3. Audio Retention & Retry Safety Tests
# =============================================================================

def test_original_audio_retained_in_storage_after_successful_transcription(upload_test_setup, monkeypatch):
    """Confirm original uploaded audio in Supabase Storage is NOT deleted on transcription success."""
    session = upload_test_setup["session"]
    fac = upload_test_setup["faculty"]
    sub = upload_test_setup["subject"]
    batch = upload_test_setup["batch"]

    # Create lecture with storage path
    lec = Lecture(
        title="Operating Systems Memory",
        subject_id=sub.id,
        batch_id=batch.id,
        faculty_id=fac.id,
        original_filename="memory.mp3",
        file_type="audio/mpeg",
        file_size=1024,
        storage_path="lectures/orig_uuid_123.mp3",
        status="uploaded",
    )
    session.add(lec)
    session.commit()
    session.refresh(lec)

    # Track calls to delete_lecture_file
    delete_called = []
    monkeypatch.setattr(storage_service, "delete_lecture_file", lambda path: delete_called.append(path))

    # Mock storage download returning audio bytes
    monkeypatch.setattr(storage_service, "download_lecture_file", lambda path: b"ID3_audio_content")

    # Mock chunking
    monkeypatch.setattr(
        audio_chunking_service,
        "chunk_audio_bytes",
        lambda file_bytes, filename: [{
            "chunk_index": 0,
            "start_time": 0.0,
            "end_time": 10.0,
            "file_bytes": file_bytes,
            "filename": "chunk_0.mp3",
        }],
    )

    # Mock Whisper
    from app.services import transcription_service
    monkeypatch.setattr(
        transcription_service,
        "translate_audio_to_english",
        lambda audio_file, filename, **kwargs: {
            "text": "Virtual memory and page tables.",
            "segments": [{"id": 0, "start": 0.0, "end": 10.0, "text": "Virtual memory and page tables."}],
        },
    )

    # Run transcription orchestration
    result = transcript_processing_service.process_lecture_transcription(session, lec.id)

    # Transcript completed successfully
    assert result.status == "completed"
    assert "Virtual memory" in result.raw_text

    # CRITICAL: delete_lecture_file was NEVER called. Original audio is retained!
    assert len(delete_called) == 0

    session.refresh(lec)
    assert lec.storage_path == "lectures/orig_uuid_123.mp3"


def test_transcription_retry_after_failure_preserves_audio(upload_test_setup, monkeypatch):
    """Verify that when transcription fails, the original audio remains in storage and can be retried."""
    session = upload_test_setup["session"]
    fac = upload_test_setup["faculty"]
    sub = upload_test_setup["subject"]
    batch = upload_test_setup["batch"]

    lec = Lecture(
        title="Fault Tolerant Systems",
        subject_id=sub.id,
        batch_id=batch.id,
        faculty_id=fac.id,
        original_filename="fault_tolerance.mp3",
        file_type="audio/mpeg",
        file_size=2048,
        storage_path="lectures/fault_tolerance_uuid.mp3",
        status="uploaded",
    )
    session.add(lec)
    session.commit()
    session.refresh(lec)

    # Attempt 1: Transcription provider throws error
    from app.services import transcription_service
    def mock_transcribe_fail(*args, **kwargs):
        raise transcription_service.TranscriptionError("Groq service rate limited")

    monkeypatch.setattr(storage_service, "download_lecture_file", lambda path: b"ID3_audio")
    monkeypatch.setattr(
        audio_chunking_service,
        "chunk_audio_bytes",
        lambda file_bytes, filename: [{
            "chunk_index": 0,
            "start_time": 0.0,
            "end_time": 5.0,
            "file_bytes": file_bytes,
            "filename": "chunk_0.mp3",
        }],
    )
    monkeypatch.setattr(transcription_service, "translate_audio_to_english", mock_transcribe_fail)

    with pytest.raises(transcript_processing_service.TranscriptProcessingError):
        transcript_processing_service.process_lecture_transcription(session, lec.id, max_retries=1)

    t = session.query(Transcript).filter(Transcript.lecture_id == lec.id).first()
    assert t.status == "failed"

    # Attempt 2: Retry transcription (now succeeds)
    monkeypatch.setattr(
        transcription_service,
        "translate_audio_to_english",
        lambda *args, **kwargs: {"text": "Fault tolerance recovered.", "segments": []},
    )

    t_retry = transcript_processing_service.process_lecture_transcription(session, lec.id)
    assert t_retry.status == "completed"
    assert t_retry.raw_text == "Fault tolerance recovered."


def test_upload_within_45mb_limit_accepted(upload_test_setup, monkeypatch):
    """Verify audio file within the 45 MB limit is accepted and stored."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    mock_upload = MagicMock(return_value="lectures/within_45mb.mp3")
    monkeypatch.setattr(storage_service, "upload_lecture_file", mock_upload)

    # 100 KB valid MP3 payload
    valid_bytes = b"ID3" + b"\x00" * 102400
    file_data = ("lecture_45mb_test.mp3", io.BytesIO(valid_bytes), "audio/mpeg")

    response = client.post(
        "/lectures/upload",
        data={"title": "45 MB Bound Test", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["file_size"] == len(valid_bytes)
    assert data["status"] == "uploaded"
    mock_upload.assert_called_once()


def test_upload_exceeding_45mb_limit_rejected_by_default_config(upload_test_setup):
    """Verify file exceeding the default 45 MB limit is rejected with clear error and advice."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    # 45 MB + 1024 bytes payload
    oversized_bytes = b"ID3" + b"\x00" * (45 * 1024 * 1024 + 1024)
    file_data = ("exceeding_45mb.mp3", io.BytesIO(oversized_bytes), "audio/mpeg")

    response = client.post(
        "/lectures/upload",
        data={"title": "Oversized 45MB Test", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "exceeds maximum allowed size of 45 MB" in detail
    assert "record mono audio at approximately 64 kbps" in detail


def test_upload_storage_service_rejection_propagates_readable_error(upload_test_setup, monkeypatch):
    """Verify that if Supabase Storage rejects the upload, a clear 502 error is returned."""
    client = upload_test_setup["client"]
    token = upload_test_setup["token"]
    batch_id = upload_test_setup["batch"].id

    def mock_upload_failure(*args, **kwargs):
        raise storage_service.StorageError("Supabase Storage object limit 50MB exceeded")

    monkeypatch.setattr(storage_service, "upload_lecture_file", mock_upload_failure)

    valid_bytes = b"ID3" + b"\x00" * 50000
    file_data = ("storage_fail.mp3", io.BytesIO(valid_bytes), "audio/mpeg")

    response = client.post(
        "/lectures/upload",
        data={"title": "Storage Failure Test", "batch_id": batch_id},
        files={"file": file_data},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 502
    assert "Storage upload failed: Supabase Storage object limit 50MB exceeded" in response.json()["detail"]

