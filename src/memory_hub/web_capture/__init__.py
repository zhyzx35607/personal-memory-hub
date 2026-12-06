"""Web page snapshot extraction and memory persistence."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from memory_hub.store import MemoryStore

from .fetch import capture_url


def save_page(
    store: MemoryStore,
    page: dict[str, str],
    *,
    note: str = "",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Save an extracted article as an ordinary searchable memory."""
    title = page.get("title", "").strip()
    text = page.get("text", "").strip()
    source_url = page.get("source_url", "").strip()
    captured_at = page.get("captured_at", "").strip()
    personal_note = note.strip()
    parsed = urlsplit(source_url)
    if not title or len(text) < 40 or not parsed.hostname or parsed.scheme not in {"http", "https"}:
        raise ValueError("page preview is incomplete")
    if not captured_at:
        raise ValueError("page preview is missing its capture time")
    try:
        datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("page preview has an invalid capture time") from error

    parts = [f"Web page snapshot captured {captured_at}.", f"Source URL: {source_url}"]
    if personal_note:
        parts.extend(["", "Personal note:", personal_note])
    parts.extend(["", "Readable text snapshot:", text])
    return store.add(
        "\n".join(parts),
        title=title,
        tags=tags or [],
        source_url=source_url,
        created_at=captured_at,
    )


__all__ = ["capture_url", "save_page"]
