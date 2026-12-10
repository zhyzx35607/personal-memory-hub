"""Local audio storage and speech-to-text for voice memories."""

from __future__ import annotations

import functools
import os
import re
import uuid
from pathlib import Path

_AUDIO_TYPES = {
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".webm": "audio/webm",
}
_STORED_NAME = re.compile(r"^[0-9a-f]{32}\.(?:aac|flac|m4a|mp3|ogg|wav|webm)$")


def audio_directory(db_path: str | Path) -> Path:
    """Return the directory beside the database used to persist uploaded audio."""
    return Path(db_path).expanduser().parent / "voice-audio"


def save_audio(data: bytes, filename: str, db_path: str | Path) -> tuple[str, Path, str]:
    """Persist audio under a generated name and return its name, path, and MIME type."""
    if not data:
        raise ValueError("语音文件不能为空")
    extension = Path(filename).suffix.lower()
    content_type = _AUDIO_TYPES.get(extension)
    if content_type is None:
        raise ValueError("仅支持 AAC、FLAC、M4A、MP3、OGG、WAV 或 WEBM 音频")

    directory = audio_directory(db_path)
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{extension}"
    path = directory / name
    temporary_path = directory / f".{name}.tmp"
    try:
        temporary_path.write_bytes(data)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return name, path, content_type


def stored_audio_path(db_path: str | Path, name: str) -> Path | None:
    """Resolve a generated audio name without allowing path traversal."""
    if not _STORED_NAME.fullmatch(name):
        return None
    path = audio_directory(db_path) / name
    return path if path.is_file() else None


@functools.lru_cache(maxsize=2)
def _load_model(model_name: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise RuntimeError(
            "语音转写依赖尚未安装，请运行 `uv sync` 安装 faster-whisper"
        ) from error
    return WhisperModel(model_name, device="cpu", compute_type="int8")


def transcribe_audio(
    audio_path: str | Path,
    *,
    language: str | None = None,
    model_name: str | None = None,
) -> str:
    """Transcribe an audio file on the CPU with a cached faster-whisper model."""
    path = Path(audio_path)
    if not path.is_file():
        raise ValueError("找不到待转写的语音文件")
    selected_model = model_name or os.environ.get("MEMORY_HUB_WHISPER_MODEL") or "small"
    model = _load_model(selected_model)
    segments, _ = model.transcribe(
        str(path),
        language=language or None,
        vad_filter=True,
    )
    transcript = " ".join(segment.text.strip() for segment in segments).strip()
    if not transcript:
        raise ValueError("没有识别到语音内容，请检查音频后重试")
    return transcript


__all__ = ["audio_directory", "save_audio", "stored_audio_path", "transcribe_audio"]
