from __future__ import annotations

import wave

import pytest

from memory_hub.voice_capture import save_audio, stored_audio_path


def test_saved_audio_is_retrievable_beside_the_memory_database(tmp_path):
    database = tmp_path / "data" / "memories.sqlite3"
    database.parent.mkdir()
    audio_path = tmp_path / "note.wav"
    with wave.open(str(audio_path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 800)

    audio_name, saved_path, content_type = save_audio(
        audio_path.read_bytes(), audio_path.name, database
    )

    assert content_type == "audio/wav"
    assert saved_path.read_bytes() == audio_path.read_bytes()
    assert stored_audio_path(database, audio_name) == saved_path
    assert stored_audio_path(database, "../memories.sqlite3") is None


def test_audio_upload_requires_nonempty_supported_file(tmp_path):
    with pytest.raises(ValueError, match="不能为空"):
        save_audio(b"", "note.wav", tmp_path / "memories.sqlite3")
    with pytest.raises(ValueError, match="仅支持"):
        save_audio(b"content", "note.txt", tmp_path / "memories.sqlite3")
