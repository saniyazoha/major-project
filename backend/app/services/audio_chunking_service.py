import json
import logging
import os
import subprocess
import tempfile
from typing import List, Dict, Any, Union, Optional

logger = logging.getLogger(__name__)

MAX_CHUNK_DURATION_SECONDS = 170.0
DEFAULT_TARGET_SAMPLE_RATE = 16000
DEFAULT_TARGET_CHANNELS = 1
DEFAULT_TARGET_BITRATE = "32k"


class AudioChunkingError(Exception):
    """Custom exception raised when audio chunking or duration probing fails."""
    pass


class AudioPreprocessingError(AudioChunkingError):
    """Custom exception raised when audio preprocessing (mono/16kHz/MP3) fails."""
    pass


def probe_audio_properties(
    file_path_or_bytes: Union[str, bytes],
    filename: str = "audio.mp3",
) -> Dict[str, Any]:
    """Use ffprobe to inspect audio stream properties (channels, sample_rate, duration, codec, bitrate)."""
    with tempfile.TemporaryDirectory() as temp_dir:
        if isinstance(file_path_or_bytes, bytes):
            if not file_path_or_bytes:
                raise AudioChunkingError("Provided audio bytes are empty")
            ext = os.path.splitext(filename)[1].lower() or ".mp3"
            probe_path = os.path.join(temp_dir, f"probe_input{ext}")
            with open(probe_path, "wb") as f:
                f.write(file_path_or_bytes)
        else:
            probe_path = file_path_or_bytes

        cmd = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_name,channels,sample_rate,bit_rate",
            "-show_entries", "format=duration,bit_rate",
            "-of", "json",
            probe_path,
        ]
        try:
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
            )
            data = json.loads(result.stdout)
            streams = data.get("streams", [])
            fmt = data.get("format", {})

            if not streams:
                raise AudioChunkingError("No audio streams found in file")

            stream = streams[0]
            channels = int(stream.get("channels", 1))
            sample_rate = int(stream.get("sample_rate", 16000))
            codec_name = stream.get("codec_name", "unknown")
            bit_rate_raw = stream.get("bit_rate") or fmt.get("bit_rate")
            bit_rate = int(bit_rate_raw) if bit_rate_raw and str(bit_rate_raw).isdigit() else None
            duration = float(fmt.get("duration", 0.0))

            return {
                "channels": channels,
                "sample_rate": sample_rate,
                "codec_name": codec_name,
                "bit_rate": bit_rate,
                "duration": duration,
            }
        except subprocess.CalledProcessError as e:
            err_msg = e.stderr.strip() if e.stderr else str(e)
            raise AudioChunkingError(f"ffprobe probe failed: {err_msg}") from e
        except json.JSONDecodeError as e:
            raise AudioChunkingError(f"Failed to parse ffprobe JSON output: {str(e)}") from e
        except FileNotFoundError as e:
            raise AudioChunkingError("ffprobe tool not found in system PATH") from e


def preprocess_audio_bytes(
    file_bytes: bytes,
    filename: str = "audio.mp3",
    target_sample_rate: int = DEFAULT_TARGET_SAMPLE_RATE,
    target_channels: int = DEFAULT_TARGET_CHANNELS,
    target_bitrate: str = DEFAULT_TARGET_BITRATE,
) -> bytes:
    """Preprocess audio to 16 kHz mono MP3 at target bitrate (default 32k) for optimal Whisper ASR.

    - Downmixes audio to mono (1 channel)
    - Resamples to 16000 Hz (Whisper's native audio rate)
    - Compresses to MP3 using libmp3lame at target_bitrate
    - Preserves voice intelligibility and technical terms while reducing bandwidth ~10x
    - Always safely manages and cleans up temporary files in TemporaryDirectory
    """
    if not file_bytes or len(file_bytes) == 0:
        raise AudioPreprocessingError("Provided audio bytes are empty")

    ext = os.path.splitext(filename)[1].lower() or ".mp3"

    with tempfile.TemporaryDirectory() as temp_dir:
        input_path = os.path.join(temp_dir, f"raw_input{ext}")
        output_path = os.path.join(temp_dir, "preprocessed.mp3")

        with open(input_path, "wb") as f:
            f.write(file_bytes)

        cmd = [
            "ffmpeg",
            "-y",
            "-i", input_path,
            "-vn",
            "-ac", str(target_channels),
            "-ar", str(target_sample_rate),
            "-c:a", "libmp3lame",
            "-b:a", target_bitrate,
            output_path,
        ]

        try:
            subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
            )
        except subprocess.CalledProcessError as e:
            err_msg = e.stderr.decode("utf-8", errors="replace").strip() if isinstance(e.stderr, bytes) else str(e.stderr)
            raise AudioPreprocessingError(f"ffmpeg audio preprocessing failed: {err_msg}") from e
        except FileNotFoundError as e:
            raise AudioPreprocessingError("ffmpeg tool not found in system PATH") from e

        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            raise AudioPreprocessingError("ffmpeg produced an empty preprocessed audio file")

        with open(output_path, "rb") as f:
            preprocessed_bytes = f.read()

        return preprocessed_bytes


def get_audio_duration_seconds(file_path: str) -> float:
    """Use ffprobe to determine the duration of an audio file in seconds."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        file_path,
    ]
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        duration = float(result.stdout.strip())
        if duration <= 0:
            raise AudioChunkingError("Probed audio duration is non-positive or invalid")
        return duration
    except subprocess.CalledProcessError as e:
        raise AudioChunkingError(f"ffprobe failed: {e.stderr.strip()}") from e
    except ValueError as e:
        raise AudioChunkingError(f"Failed to parse ffprobe duration output: {str(e)}") from e
    except FileNotFoundError as e:
        raise AudioChunkingError("ffprobe tool not found in system PATH") from e


def chunk_audio_bytes(
    file_bytes: bytes,
    filename: str = "audio.mp3",
    max_chunk_duration: float = MAX_CHUNK_DURATION_SECONDS,
    preprocess: bool = False,
) -> List[Dict[str, Any]]:
    """Chunk raw audio bytes into sequential segments of <= max_chunk_duration seconds.

    If preprocess=True, standardizes input to 16 kHz mono MP3 before chunking.

    Returns a list of dictionaries with metadata:
        - chunk_index: int
        - start_time: float
        - end_time: float
        - file_bytes: bytes
        - filename: str

    Always cleans up temporary files on success and failure using TemporaryDirectory.
    """
    if not file_bytes or len(file_bytes) == 0:
        raise AudioChunkingError("Provided audio bytes are empty")

    if preprocess:
        file_bytes = preprocess_audio_bytes(file_bytes, filename=filename)
        filename = f"{os.path.splitext(filename)[0]}.mp3"

    ext = os.path.splitext(filename)[1].lower() or ".mp3"
    stem = os.path.splitext(filename)[0] or "chunk"

    with tempfile.TemporaryDirectory() as temp_dir:
        input_path = os.path.join(temp_dir, f"input{ext}")
        with open(input_path, "wb") as f:
            f.write(file_bytes)

        duration = get_audio_duration_seconds(input_path)

        if duration <= max_chunk_duration:
            return [
                {
                    "chunk_index": 0,
                    "start_time": 0.0,
                    "end_time": round(duration, 3),
                    "file_bytes": file_bytes,
                    "filename": f"{stem}_chunk_0{ext}",
                }
            ]

        chunks = []
        start_time = 0.0
        chunk_index = 0

        while start_time < duration:
            end_time = min(start_time + max_chunk_duration, duration)
            chunk_duration = end_time - start_time
            chunk_filename = f"{stem}_chunk_{chunk_index}{ext}"
            output_path = os.path.join(temp_dir, f"chunk_{chunk_index}{ext}")

            cmd = [
                "ffmpeg",
                "-y",
                "-ss", str(start_time),
                "-t", str(chunk_duration),
                "-i", input_path,
                "-c", "copy",
                output_path,
            ]

            try:
                subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                )
            except subprocess.CalledProcessError as e:
                err_msg = e.stderr.decode("utf-8", errors="replace").strip() if isinstance(e.stderr, bytes) else str(e.stderr)
                raise AudioChunkingError(f"ffmpeg chunking failed at chunk {chunk_index}: {err_msg}") from e
            except FileNotFoundError as e:
                raise AudioChunkingError("ffmpeg tool not found in system PATH") from e

            if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                raise AudioChunkingError(f"ffmpeg produced empty chunk file for chunk {chunk_index}")

            with open(output_path, "rb") as f:
                chunk_bytes = f.read()

            chunks.append(
                {
                    "chunk_index": chunk_index,
                    "start_time": round(start_time, 3),
                    "end_time": round(end_time, 3),
                    "file_bytes": chunk_bytes,
                    "filename": chunk_filename,
                }
            )

            start_time = end_time
            chunk_index += 1

        return chunks
