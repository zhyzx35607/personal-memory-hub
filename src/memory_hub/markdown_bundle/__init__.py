"""Build portable Markdown documents from selected memories."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping


def resolve_selected_memories(
    ids: object,
    getter: Callable[[int], Mapping[str, object] | None],
) -> list[Mapping[str, object]]:
    """Resolve an explicit, ordered list of unique memory IDs."""
    if not isinstance(ids, list) or not ids or not all(
        isinstance(memory_id, int)
        and not isinstance(memory_id, bool)
        and memory_id > 0
        for memory_id in ids
    ):
        raise ValueError("ids 必须是非空正整数列表")
    if len(set(ids)) != len(ids):
        raise ValueError("ids 不能重复")

    records: list[Mapping[str, object]] = []
    for memory_id in ids:
        record = getter(memory_id)
        if record is None:
            raise LookupError(f"找不到记忆 #{memory_id}")
        records.append(record)
    return records


def _plain_heading(value: object, fallback: str) -> str:
    text = str(value or "").strip()
    return " ".join(text.splitlines()) or fallback


def render_bundle(
    memories: Iterable[Mapping[str, object]],
    notes: Mapping[int, str] | None = None,
    title: str = "个人记忆知识包",
) -> str:
    """Render selected memory records as a portable Markdown knowledge bundle.

    Memory dictionaries use the same fields returned by ``MemoryStore.get``.
    ``notes`` supplies optional per-memory export notes keyed by memory ID.
    Saved memory and bookmark notes remain separate sections when present.
    """
    records = list(memories)
    if not records:
        raise ValueError("至少选择一条记忆才能生成 Markdown 知识包")

    sections = [f"# {_plain_heading(title, '个人记忆知识包')}"]
    for position, memory in enumerate(records, start=1):
        memory_title = _plain_heading(
            memory.get("title"), f"无标题记忆 #{memory.get('id') or position}"
        )
        sections.extend(["", f"## {memory_title}"])

        memory_id = memory.get("id")
        if memory_id is not None:
            sections.append(f"记忆编号：#{memory_id}")

        created_at = str(memory.get("created_at") or "").strip()
        sections.append(f"记录时间：{created_at or '未记录'}")

        tags = memory.get("tags")
        if isinstance(tags, str):
            tags = [tags]
        if isinstance(tags, Iterable):
            tag_values = [str(tag).strip() for tag in tags if str(tag).strip()]
            if tag_values:
                sections.append("标签：" + "、".join(tag_values))

        source_url = str(memory.get("source_url") or "").strip()
        if source_url:
            sections.append(f"原始链接：{source_url}")

        source_file = str(memory.get("source_file") or "").strip()
        if source_file:
            sections.append(f"来源文件：{source_file}")

        source_conversation_id = str(memory.get("source_conversation_id") or "").strip()
        source_conversation_branch = str(
            memory.get("source_conversation_branch") or ""
        ).strip()
        if source_conversation_id:
            sections.append(f"来源会话：{source_conversation_id}")
        if source_conversation_branch:
            sections.append(f"来源分支：{source_conversation_branch}")

        if not any((source_url, source_file, source_conversation_id, source_conversation_branch)):
            sections.append("来源：未记录")

        if memory.get("record_type") == "bookmark":
            folders = memory.get("bookmark_folders") or memory.get("folder_paths") or []
            if isinstance(folders, str):
                folders = [folders]
            if isinstance(folders, Iterable):
                folder_values = [str(folder).strip() for folder in folders if str(folder).strip()]
                if folder_values:
                    sections.append("书签文件夹：" + "、".join(folder_values))

        saved_note = memory.get("personal_note") or memory.get("note")
        bookmark_note = memory.get("bookmark_note")
        export_note = notes.get(memory_id) if notes is not None and memory_id in notes else None
        note_sections = (
            ("个人备注", saved_note),
            ("书签备注", bookmark_note),
            ("本次导出备注", export_note),
        )
        included_notes: set[str] = set()
        for heading, note in note_sections:
            note_text = str(note or "").strip()
            if note_text and note_text not in included_notes:
                sections.extend(["", f"### {heading}", "", note_text])
                included_notes.add(note_text)

        content = "" if memory.get("record_type") == "bookmark" else str(
            memory.get("content") or ""
        ).strip()
        if content:
            sections.extend(["", "### 内容", "", content])

    return "\n".join(sections).rstrip() + "\n"


render_markdown_bundle = render_bundle


__all__ = ["render_bundle", "render_markdown_bundle", "resolve_selected_memories"]
