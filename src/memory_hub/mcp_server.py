"""Expose the local memory store through the Model Context Protocol."""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from memory_hub.store import MemoryStore, default_db_path


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def create_server(db_path: str | os.PathLike[str] | None = None) -> FastMCP:
    """Create a server backed by the selected local SQLite database."""
    path = db_path or os.environ.get("MEMORY_HUB_DB") or default_db_path()
    store = MemoryStore(path)
    server = FastMCP("memory-hub")

    @server.tool()
    def remember(content: str, tags: list[str] | None = None) -> str:
        """Save a memory with optional tags and return the saved note as JSON."""
        return _json(store.add(content, tags=tags or []))

    @server.tool()
    def search(query: str, tag: str | None = None, limit: int = 10) -> str:
        """Search memories by text and optionally filter by tag."""
        return _json(store.search(query, tag=tag, limit=limit))

    @server.tool()
    def get(note_id: int) -> str:
        """Retrieve one memory by its direct note identifier."""
        return _json(store.get(note_id))

    @server.tool()
    def forget(note_id: int) -> str:
        """Delete a memory by its direct note identifier."""
        deleted = store.delete(note_id)
        return _json({"id": note_id, "deleted": bool(deleted)})

    return server


def run_server(db_path: str | os.PathLike[str] | None = None) -> None:
    """Run the MCP server over stdio for local MCP clients."""
    create_server(db_path).run(transport="stdio")
