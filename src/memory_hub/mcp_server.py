"""Expose the local memory store through the Model Context Protocol."""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from memory_hub.context_packs import ContextPackStore
from memory_hub.export import (
    export_memories as select_export_memories,
)
from memory_hub.export import (
    render_json as render_export_json,
)
from memory_hub.export import (
    render_markdown as render_export_markdown,
)
from memory_hub.inbox import InboxStore
from memory_hub.people import PeopleStore
from memory_hub.profiles import ProfileStore
from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore, default_db_path
from memory_hub.topic_digest import TopicDigestStore


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _result_card(record: dict[str, Any]) -> dict[str, Any]:
    """Keep MCP search responses short while retaining a path to the source."""
    note_id = record.get("id")
    card = {
        "id": note_id,
        "record_type": record.get("record_type", "note"),
        "title": record.get("title"),
        "date": record.get("date") or str(record.get("created_at", ""))[:10],
        "snippet": record.get("snippet") or str(record.get("content", ""))[:240],
        "matched_terms": record.get("matched_terms", []),
        "tags": record.get("tags", []),
        "people": record.get("people", []),
        "project": record.get("project"),
        "projects": record.get("projects", []),
    }
    source_action = record.get("source_action")
    if note_id is not None:
        if isinstance(source_action, dict):
            source_action = {**source_action, "tool": "get", "note_id": note_id}
        else:
            source_action = {"tool": "get", "note_id": note_id}
    if source_action is not None:
        card["source_action"] = source_action
    if record.get("neighbors"):
        card["neighbors"] = [_result_card(neighbor) for neighbor in record["neighbors"]]
    return card


def _timeline_cards(timeline: dict[str, Any]) -> dict[str, Any]:
    """Shape timeline groups into concise cards suitable for assistant output."""
    return {
        **{key: value for key, value in timeline.items() if key != "groups"},
        "groups": [
            {
                **{key: value for key, value in group.items() if key != "results"},
                "results": [_result_card(record) for record in group.get("results", [])],
            }
            for group in timeline.get("groups", [])
        ],
    }


def create_server(db_path: str | os.PathLike[str] | None = None) -> FastMCP:
    """Create a server backed by the selected local SQLite database."""
    path = db_path or os.environ.get("MEMORY_HUB_DB") or default_db_path()
    store = MemoryStore(path)
    inbox = InboxStore(path)
    context_packs = ContextPackStore(path)
    topic_digests = TopicDigestStore(memory_store=store)
    people = PeopleStore(path)
    profiles = ProfileStore(path)
    server = FastMCP("memory-hub")

    @server.tool()
    def remember(
        content: str,
        tags: list[str] | None = None,
        people: list[str] | None = None,
        project: str | None = None,
        record_type: str = "note",
        source_url: str | None = None,
    ) -> str:
        """Save a note or inbox item with optional links and source URL."""
        return _json(
            store.add(
                content,
                tags=tags or [],
                people=people or [],
                project=project,
                record_type=record_type,
                source_url=source_url,
            )
        )

    @server.tool()
    def search(
        query: str,
        tag: str | None = None,
        person: str | None = None,
        project: str | None = None,
        after: str | None = None,
        before: str | None = None,
        limit: int = 10,
    ) -> str:
        """Search memories and return short, source-linked result cards."""
        records = store.search(
            query,
            tag=tag,
            person=person,
            project=project,
            after=after,
            before=before,
            limit=limit,
        )
        return _json([_result_card(record) for record in records])

    @server.tool()
    def export_memories(
        query: str = "",
        tags: list[str] | None = None,
        person: str | None = None,
        project: str | None = None,
        folder: str | None = None,
        source: str | None = None,
        after: str | None = None,
        before: str | None = None,
        date_basis: str = "capture",
        format: str = "markdown",
    ) -> str:
        """按查询条件（包括来源）筛选记忆，导出保留标题、正文和元信息的 Markdown 或 JSON。"""
        output_format = (format or "").strip().casefold()
        if output_format == "md":
            output_format = "markdown"
        if output_format not in {"markdown", "json"}:
            raise ValueError("导出格式必须为 markdown 或 json")

        exported = select_export_memories(
            store,
            query=query,
            tags=tags or (),
            person=person,
            project=project,
            folder=folder,
            source=source,
            after=after,
            before=before,
            date_basis=date_basis,
        )
        if output_format == "json":
            return render_export_json(exported)
        return render_export_markdown(exported)

    @server.tool()
    def timeline(
        query: str = "",
        tag: str | None = None,
        person: str | None = None,
        project: str | None = None,
        after: str | None = None,
        before: str | None = None,
        limit: int = 10,
    ) -> str:
        """Group matching memories by date and return concise source-linked cards."""
        result = store.search_timeline(
            query,
            tag=tag,
            person=person,
            project=project,
            after=after,
            before=before,
            limit=limit,
        )
        return _json(_timeline_cards(result))

    @server.tool()
    def project_timeline(
        project: str,
        after: str,
        before: str,
        query: str = "",
        date_basis: str = "capture",
        timezone: str | None = None,
        limit: int = 500,
    ) -> str:
        """按项目和可选关键词查询完整记忆时间线。

        after 和 before 使用 YYYY-MM-DD，且首尾日期均包含。date_basis 默认为
        capture（记录日期）；设为 occurrence 时使用已保存的事件日期，缺失时
        回退到记录日期。日期范围和记录日期按 timezone 计算；未指定时使用
        进程本地时区，也可提供 IANA 时区名。结果按日期、记录时刻从早到晚排列。
        无结果时请核对项目名称和日期范围，或扩大范围、调整关键词后重试。
        每条结果的 id 可传给 get 工具读取原始记忆。
        """
        result = store.timeline(
            query,
            project=project,
            after=after,
            before=before,
            basis=date_basis,
            timezone_name=timezone,
            limit=limit,
        )
        if not result.get("count"):
            result["message"] = (
                "未找到符合条件的项目时间线记录。请核对项目名称和日期范围，"
                "或扩大日期范围、调整关键词后重试。"
            )
        return _json(result)

    @server.tool()
    def get(note_id: int) -> str:
        """按记忆编号读取完整原始记录及其已保存来源。"""
        return _json(store.get(note_id))

    @server.tool()
    def forget(note_id: int) -> str:
        """Delete a memory by its direct note identifier."""
        deleted = store.delete(note_id)
        return _json({"id": note_id, "deleted": bool(deleted)})

    @server.tool()
    def capture(
        content: str,
        tags: list[str] | None = None,
        source_url: str | None = None,
        source: str | None = None,
    ) -> str:
        """Quickly save text or a link to the capture inbox."""
        return _json(inbox.capture(content, tags=tags, source_url=source_url, source=source))

    @server.tool()
    def capture_url(
        url: str,
        note: str = "",
        tags: list[str] | None = None,
        save: bool = False,
        development_mode: bool = False,
    ) -> str:
        """Preview a public article, then fetch and save it as a searchable snapshot.

        Call with save=False to inspect the extracted title and readable text. Call
        again with save=True to fetch the URL and save the current snapshot.
        development_mode permits local HTTP fixture URLs for development only.
        """
        from memory_hub.web_capture import capture_url as fetch_page
        from memory_hub.web_capture import save_page

        page = fetch_page(url, allow_local=development_mode)
        if not save:
            return _json({"saved": False, **page})
        return _json({"saved": True, **save_page(store, page, note=note, tags=tags)})

    @server.tool()
    def review_inbox(on: str = "today", limit: int = 100) -> str:
        """List unprocessed inbox items for a date with related memory suggestions."""
        return _json(inbox.review(on=on, limit=limit))

    @server.tool()
    def edit_inbox(item_id: int, content: str) -> str:
        """Edit the text of an unprocessed inbox item."""
        return _json(inbox.edit(item_id, content))

    @server.tool()
    def tag_inbox(item_id: int, tags: list[str]) -> str:
        """Replace the tags on an inbox item."""
        return _json(inbox.tag(item_id, tags))

    @server.tool()
    def archive_inbox(item_id: int) -> str:
        """Archive an inbox item without promoting it to searchable memory."""
        return _json(inbox.archive(item_id))

    @server.tool()
    def promote_inbox(item_id: int, title: str | None = None, tags: list[str] | None = None) -> str:
        """Promote an inbox item into a searchable memory record."""
        return _json(inbox.promote(item_id, title=title, tags=tags))

    @server.tool()
    def person(person_id: int) -> str:
        """Retrieve a person's notes, linked memories, and source links."""
        return _json(people.show(person_id))

    @server.tool()
    def people_find(query: str = "") -> str:
        """Find people by canonical name, display name, or alias."""
        return _json(people.find(query))

    @server.tool()
    def people_add(
        name: str,
        display_name: str | None = None,
        aliases: list[str] | None = None,
    ) -> str:
        """Create a person page with an optional display name and aliases."""
        return _json(people.add(name, display_name=display_name, aliases=aliases))

    @server.tool()
    def person_lookup(name: str) -> str:
        """Retrieve a person's page by canonical name, display name, or alias."""
        return _json(people.show(name))

    @server.tool()
    def people_update(
        person_id: int,
        display_name: str | None = None,
        aliases: list[str] | None = None,
        clear_display_name: bool = False,
    ) -> str:
        """Set a person's display name and aliases."""
        return _json(people.update(
            person_id,
            display_name=display_name,
            aliases=aliases,
            clear_display_name=clear_display_name,
        ))

    @server.tool()
    def person_link_memory(person_id: int, memory_id: int) -> str:
        """Explicitly link an existing memory to a person."""
        return _json(people.link_memory(person_id, memory_id))

    @server.tool()
    def person_unlink_memory(person_id: int, memory_id: int) -> str:
        """Remove a person-memory link while keeping the memory."""
        return _json({
            "person_id": person_id,
            "memory_id": memory_id,
            "unlinked": people.unlink_memory(person_id, memory_id),
        })

    @server.tool()
    def person_note(
        person_id: int,
        content: str,
        memory_ids: list[int] | None = None,
        pinned: bool = False,
        follow_up: str | None = None,
        commitment: str | None = None,
    ) -> str:
        """Save an attributed meeting note, optionally linked to existing memories."""
        return _json(people.note(
            person_id,
            content,
            memory_ids=memory_ids,
            pinned=pinned,
            follow_up=follow_up,
            commitment=commitment,
        ))

    @server.tool()
    def person_note_edit(
        note_id: int,
        content: str | None = None,
        pinned: bool | None = None,
    ) -> str:
        """Edit a person's note or change whether it is pinned."""
        return _json(people.edit_note(note_id, content=content, pinned=pinned))

    @server.tool()
    def profile(
        name: str,
        kind: str | None = None,
        aliases: list[str] | None = None,
        pinned: list[int] | None = None,
        hidden: list[int] | None = None,
        corrections: dict[str, str | None] | None = None,
    ) -> str:
        """Look up a person or project profile, or update its displayed details."""
        if any(value is not None for value in (aliases, pinned, hidden, corrections)):
            return _json(profiles.update(
                name, kind, aliases=aliases, pinned=pinned, hidden=hidden, corrections=corrections
            ))
        return _json(profiles.get(name, kind))

    @server.tool()
    def export_profile(name: str, kind: str | None = None, format: str = "markdown") -> str:
        """Export a person or project profile as Markdown or JSON."""
        result = profiles.export(name, kind, format=format)
        return _json(result) if isinstance(result, dict) else str(result or "")

    @server.tool()
    def follow_up_agenda(on: str | None = None) -> str:
        """List overdue and upcoming follow-ups, defaulting to today."""
        return _json(people.agenda(on))

    projects = ProjectStore(path)

    @server.tool()
    def project_link(project: str, memory_id: int, kind: str) -> str:
        """Attach an existing memory to a project as a decision, question, or next step."""
        return _json(projects.link(project, memory_id, kind))

    @server.tool()
    def project_brief(project: str) -> str:
        """Return a Markdown status brief for a project with links to source memories."""
        return projects.brief(project, format="markdown")

    @server.tool()
    def context_packs_list() -> str:
        """List saved context packs by name, ID, and output length target."""
        return _json([
            {key: pack[key] for key in ("id", "name", "word_target", "memory_ids")}
            for pack in context_packs.list()
        ])

    @server.tool()
    def context_pack(pack_id_or_name: str) -> str:
        """Return the exact rendered Markdown for a saved context pack."""
        pack = context_packs.get(pack_id_or_name)
        if pack is None:
            return _json({"error": f"Context pack {pack_id_or_name!r} was not found"})
        return context_packs.render(pack_id_or_name)

    @server.tool()
    def topic_digests_list(query: str = "", limit: int = 50) -> str:
        """List saved topic digests, optionally matching their title or body."""
        digests = (
            topic_digests.search(query, limit=limit)
            if query.strip()
            else topic_digests.list(limit=limit)
        )
        return _json(digests)

    @server.tool()
    def topic_digest(digest_id: int) -> str:
        """Retrieve one topic digest and its ordered source memories."""
        digest = topic_digests.get(digest_id)
        if digest is None:
            return _json({"error": f"Topic digest {digest_id!r} was not found"})
        return _json(digest)

    @server.tool()
    def topic_digest_create(title: str, body: str, memory_ids: list[int]) -> str:
        """Create a topic digest with an ordered list of source-memory citations."""
        try:
            digest = topic_digests.create(title, body, memory_ids)
        except ValueError as error:
            return _json({"error": str(error)})
        return _json(digest)

    @server.tool()
    def topic_digest_update(
        digest_id: int,
        title: str | None = None,
        body: str | None = None,
        memory_ids: list[int] | None = None,
    ) -> str:
        """Update a topic digest's editable fields and ordered source citations."""
        try:
            digest = topic_digests.update(
                digest_id,
                title=title,
                body=body,
                memory_ids=memory_ids,
            )
        except ValueError as error:
            return _json({"error": str(error)})
        if digest is None:
            return _json({"error": f"Topic digest {digest_id!r} was not found"})
        return _json(digest)

    return server


def run_server(db_path: str | os.PathLike[str] | None = None) -> None:
    """Run the MCP server over stdio for local MCP clients."""
    create_server(db_path).run(transport="stdio")
