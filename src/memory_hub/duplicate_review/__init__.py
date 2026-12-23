"""Find and review similar memory records."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from itertools import combinations
from typing import Iterable

from memory_hub.store import MemoryStore, _fts_query


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS duplicate_review_decisions (
               group_key TEXT PRIMARY KEY,
               decision TEXT NOT NULL CHECK (decision IN ('keep')),
               created_at TEXT NOT NULL
           )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS duplicate_review_sources (
               note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
               position INTEGER NOT NULL,
               source_json TEXT NOT NULL,
               PRIMARY KEY (note_id, position)
           )"""
    )


def _group_key(ids: Iterable[int]) -> str:
    return json.dumps(sorted(set(ids)), separators=(",", ":"))


def _tokens(record: dict[str, object]) -> Counter[str]:
    text = " ".join(
        part for part in (str(record.get("title") or ""), str(record.get("content") or "")) if part
    ).casefold()
    chunks = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text)
    tokens: Counter[str] = Counter()
    latin: list[str] = []
    for chunk in chunks:
        if chunk[0].isascii():
            tokens[chunk] += 2 if chunk == record.get("title") else 1
            latin.append(chunk)
        else:
            if len(chunk) == 1:
                tokens[chunk] += 1
            else:
                tokens.update(chunk[index:index + 2] for index in range(len(chunk) - 1))
    tokens.update(f"{left}_{right}" for left, right in zip(latin, latin[1:]))
    return tokens


def _similarity(
    left: Counter[str], right: Counter[str], idf: dict[str, float]
) -> float:
    shared = left.keys() & right.keys()
    if not shared:
        return 0.0
    dot = sum(left[token] * right[token] * idf[token] ** 2 for token in shared)
    left_norm = math.sqrt(sum(value * value * idf[token] ** 2 for token, value in left.items()))
    right_norm = math.sqrt(sum(value * value * idf[token] ** 2 for token, value in right.items()))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _similar_excerpt(record: dict[str, object], other: dict[str, object]) -> str:
    """Return the sentence in a record that best matches another record."""
    content = str(record.get("content") or "").strip()
    if not content:
        return str(record.get("title") or "")
    other_tokens = _tokens(other)
    sentences = [part.strip() for part in re.split(r"(?<=[。！？.!?])\s*|\n+", content) if part.strip()]
    if not sentences:
        sentences = [content]
    best = max(
        sentences,
        key=lambda sentence: sum(_tokens({"content": sentence}).get(token, 0) for token in other_tokens),
    )
    if len(best) > 280:
        best = best[:277].rstrip() + "…"
    return best


def find_similar_records(
    store: MemoryStore,
    text: str,
    threshold: float = 0.30,
    limit: int = 10,
) -> list[dict[str, object]]:
    """Return notes most similar to text without changing review state."""
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(threshold)
        or not 0 <= threshold <= 1
    ):
        raise ValueError("相似度阈值必须在 0 到 1 之间")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("结果数量必须是非负整数")
    if not isinstance(text, str):
        raise TypeError("相似记忆文本必须是字符串")
    if limit == 0 or not text.strip():
        return []

    query_record: dict[str, object] = {"content": text}
    query_tokens = _tokens(query_record)
    if not query_tokens:
        return []

    with store._connection() as connection:
        rows = connection.execute(
            """SELECT id, title, content, created_at, source_url, source_file,
                      source_conversation_id, source_conversation_branch, folder_path
               FROM notes WHERE record_type = 'note' ORDER BY id"""
        ).fetchall()
        records = [dict(row) for row in rows]

    token_sets = [_tokens(record) for record in records]
    count = len(records)
    document_frequency = Counter(token for tokens in token_sets for token in tokens)
    for token in query_tokens:
        document_frequency.setdefault(token, 0)
    idf = {
        token: math.log(1 + count / (1 + frequency)) + 1
        for token, frequency in document_frequency.items()
    }
    matches: list[tuple[float, int, dict[str, object]]] = []
    for record, record_tokens in zip(records, token_sets):
        score = _similarity(query_tokens, record_tokens, idf)
        if score < threshold:
            continue
        matches.append((score, int(record["id"]), record))
    matches.sort(key=lambda match: (-match[0], match[1]))

    results: list[dict[str, object]] = []
    for score, record_id, record in matches[:limit]:
        results.append({
            "id": record_id,
            "title": record["title"],
            "content": record["content"],
            "created_at": record["created_at"],
            "source_url": record.get("source_url"),
            "source_file": record.get("source_file"),
            "source_conversation_id": record.get("source_conversation_id"),
            "source_conversation_branch": record.get("source_conversation_branch"),
            "folder_path": record.get("folder_path"),
            "score": round(score, 4),
            "snippet": _similar_excerpt(record, query_record),
        })
    return results


def find_groups(
    store: MemoryStore,
    threshold: float = 0.48,
    query: str = "",
    tag: str | None = None,
    *,
    tags: Iterable[str] | str | None = None,
    entity: str | None = None,
) -> list[dict[str, object]]:
    """Return similar note pairs, optionally narrowed by search words, tags, or entity."""
    if not 0 <= threshold <= 1:
        raise ValueError("相似度阈值必须在 0 到 1 之间")
    if entity is not None and not isinstance(entity, str):
        raise TypeError("实体必须是字符串")
    selected_entity = entity.strip().casefold() if entity is not None else None
    if entity is not None and not selected_entity:
        raise ValueError("实体不能为空")
    requested_tags = [tags] if isinstance(tags, str) else list(tags or [])
    if tag is not None:
        requested_tags.append(tag)
    selected_tags = {
        str(tag).strip().casefold()
        for tag in requested_tags
        if str(tag).strip()
    }
    query_match = _fts_query(query)
    if query.strip() and not query_match:
        return []
    with store._connection() as connection:
        tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        rows = connection.execute(
            "SELECT * FROM notes WHERE record_type = 'note' ORDER BY id"
        ).fetchall()
        records = [store._note(row, connection) for row in rows]
        if selected_entity is not None:
            records = [
                record
                for record in records
                if selected_entity in {
                    str(value).strip().casefold()
                    for value in [
                        *(record.get("people") or []),
                        *(record.get("projects") or []),
                    ]
                    if str(value).strip()
                }
            ]
        matching_ids: set[int] | None = None
        if query_match:
            matching_ids = {
                int(row["id"])
                for row in connection.execute(
                    "SELECT notes.id FROM notes_fts JOIN notes ON notes.id = notes_fts.rowid "
                    "WHERE notes.record_type = 'note' AND notes_fts MATCH ?",
                    (query_match,),
                )
            }
        if re.search(r"[\u3400-\u9fff]", query):
            query_tokens = _tokens({"content": query})
            needed = max(1, math.ceil(len(query_tokens) / 2))
            cjk_matches = {
                int(record["id"])
                for record in records
                if len(query_tokens.keys() & _tokens(record).keys()) >= needed
            }
            matching_ids = cjk_matches if matching_ids is None else matching_ids | cjk_matches
        if selected_tags:
            tag_matching_ids = {
                int(record["id"])
                for record in records
                if selected_tags.issubset(
                    str(tag).casefold() for tag in (record.get("tags") or [])
                )
            }
            matching_ids = (
                tag_matching_ids if matching_ids is None else matching_ids & tag_matching_ids
            )
        token_sets = [_tokens(record) for record in records]
        count = len(records)
        document_frequency = Counter(
            token for tokens in token_sets for token in tokens
        )
        idf = {
            token: math.log(1 + count / (1 + frequency)) + 1
            for token, frequency in document_frequency.items()
        }
        reviewed = (
            {
                row["group_key"]
                for row in connection.execute("SELECT group_key FROM duplicate_review_decisions")
            }
            if "duplicate_review_decisions" in tables
            else set()
        )

    groups: list[dict[str, object]] = []
    superseded_ids = {
        int(record["supersedes_id"])
        for record in records
        if record.get("supersedes_id") is not None
    }
    for left_index, right_index in combinations(range(count), 2):
        left = records[left_index]
        right = records[right_index]
        if matching_ids is not None and not (
            int(left["id"]) in matching_ids or int(right["id"]) in matching_ids
        ):
            continue
        key = _group_key((int(left["id"]), int(right["id"])))
        if key in reviewed:
            continue
        score = _similarity(token_sets[left_index], token_sets[right_index], idf)
        if score >= threshold:
            snippets = [
                _similar_excerpt(left, right),
                _similar_excerpt(right, left),
            ]
            left_text = " ".join(
                part.strip().casefold()
                for part in (str(left.get("title") or ""), str(left.get("content") or ""))
            )
            right_text = " ".join(
                part.strip().casefold()
                for part in (str(right.get("title") or ""), str(right.get("content") or ""))
            )
            signals = ["repeated"] if left_text == right_text else ["possible_conflict"]
            if left.get("reviewed_at") is None or right.get("reviewed_at") is None:
                signals.append("needs_review")
            if (
                left.get("supersedes_id") is not None
                or right.get("supersedes_id") is not None
                or int(left["id"]) in superseded_ids
                or int(right["id"]) in superseded_ids
            ):
                signals.append("overwritten")
            groups.append({
                "id": f"{left['id']}-{right['id']}",
                "score": round(score, 4),
                "entity": entity.strip() if entity is not None else None,
                "signals": signals,
                "records": [left, right],
                "similar_content": snippets,
                "snippet_left": snippets[0],
                "snippet_right": snippets[1],
            })
    groups.sort(key=lambda group: (-float(group["score"]), str(group["id"])))
    return groups


def mark_kept(store: MemoryStore, ids: Iterable[int]) -> dict[str, object]:
    """Record that these similar notes were reviewed and should remain separate."""
    selected = sorted(set(int(note_id) for note_id in ids))
    if len(selected) < 2:
        raise ValueError("分别保留至少需要两个记忆编号")
    with store._connection() as connection:
        _ensure_schema(connection)
        placeholders = ",".join("?" for _ in selected)
        found = {
            row["id"] for row in connection.execute(
                f"SELECT id FROM notes WHERE id IN ({placeholders}) AND record_type = 'note'",
                selected,
            )
        }
        missing = [note_id for note_id in selected if note_id not in found]
        if missing:
            raise ValueError(f"找不到记忆编号：{', '.join(map(str, missing))}")
        created_at = _now()
        for left, right in combinations(selected, 2):
            connection.execute(
                "INSERT OR REPLACE INTO duplicate_review_decisions(group_key, decision, created_at) "
                "VALUES (?, 'keep', ?)",
                (_group_key((left, right)), created_at),
            )
    return {"decision": "keep", "kept_ids": selected}


def _merge_links(
    connection: sqlite3.Connection, keep_id: int, merge_ids: list[int], now: str
) -> None:
    tables = {
        row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    for source_id in merge_ids:
        if "person_memories" in tables:
            connection.execute(
                "INSERT OR IGNORE INTO person_memories(person_id, memory_id, created_at) "
                "SELECT person_id, ?, created_at FROM person_memories WHERE memory_id = ?",
                (keep_id, source_id),
            )
        if "person_note_memories" in tables:
            connection.execute(
                "INSERT OR IGNORE INTO person_note_memories(person_note_id, memory_id) "
                "SELECT person_note_id, ? FROM person_note_memories WHERE memory_id = ?",
                (keep_id, source_id),
            )
        if "person_notes" in tables:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(person_notes)")}
            if "memory_id" in columns:
                connection.execute(
                    "UPDATE person_notes SET memory_id = ? WHERE memory_id = ?",
                    (keep_id, source_id),
                )
        if "review_cards" in tables:
            connection.execute(
                "UPDATE review_cards SET note_id = ?, updated_at = ? WHERE note_id = ?",
                (keep_id, now, source_id),
            )
        if "project_items" in tables:
            source_items = connection.execute(
                "SELECT * FROM project_items WHERE memory_id = ?", (source_id,)
            ).fetchall()
            for item in source_items:
                existing = connection.execute(
                    "SELECT id, status FROM project_items WHERE project_id = ? AND memory_id = ?",
                    (item["project_id"], keep_id),
                ).fetchone()
                if existing is None:
                    connection.execute(
                        "UPDATE project_items SET memory_id = ?, updated_at = ? WHERE id = ?",
                        (keep_id, now, item["id"]),
                    )
                else:
                    status = "open" if "open" in (existing["status"], item["status"]) else "resolved"
                    connection.execute(
                        "UPDATE project_items SET status = ?, updated_at = ? WHERE id = ?",
                        (status, now, existing["id"]),
                    )


def merge_records(
    store: MemoryStore, keep_id: int, merge_ids: Iterable[int], content: str
) -> dict[str, object]:
    """Apply confirmed content to a primary note and preserve merged source records."""
    keep_id = int(keep_id)
    selected = list(dict.fromkeys(int(note_id) for note_id in merge_ids))
    content = content.strip()
    if not selected or keep_id in selected:
        raise ValueError("请指定与主记忆不同的合并记忆编号")
    if not content:
        raise ValueError("合并后的正文不能为空")

    with store._connection() as connection:
        _ensure_schema(connection)
        all_ids = [keep_id, *selected]
        placeholders = ",".join("?" for _ in all_ids)
        rows = connection.execute(
            f"SELECT * FROM notes WHERE id IN ({placeholders})", all_ids
        ).fetchall()
        by_id = {int(row["id"]): row for row in rows}
        missing = [note_id for note_id in all_ids if note_id not in by_id]
        if missing:
            raise ValueError(f"找不到记忆编号：{', '.join(map(str, missing))}")
        if any(by_id[note_id]["record_type"] != "note" for note_id in all_ids):
            raise ValueError("只能合并普通记忆条目")

        records = {note_id: store._note(by_id[note_id], connection) for note_id in all_ids}
        snapshots = [records[note_id] for note_id in all_ids]
        source_ids = selected
        originals: list[dict[str, object]] = []
        for record in snapshots:
            prior = record.get("merged_sources") or []
            originals.extend(item for item in prior if isinstance(item, dict))
            originals.append(record)
        main = records[keep_id]
        all_tags = list(dict.fromkeys(
            str(tag) for record in snapshots for tag in (record.get("tags") or [])
        ))
        all_people = list(dict.fromkeys(
            str(person) for record in snapshots for person in (record.get("people") or [])
        ))
        project = main.get("project") or next(
            (record.get("project") for record in snapshots[1:] if record.get("project")), None
        )
        now = _now()
        connection.execute(
            """UPDATE notes SET content = ?, people_json = ?, project = ?, updated_at = ?
               WHERE id = ?""",
            (content, json.dumps(all_people, ensure_ascii=False), project, now, keep_id),
        )
        store._save_tags(connection, keep_id, all_tags)
        _merge_links(connection, keep_id, source_ids, now)
        connection.execute("DELETE FROM duplicate_review_sources WHERE note_id = ?", (keep_id,))
        connection.executemany(
            "INSERT INTO duplicate_review_sources(note_id, position, source_json) VALUES (?, ?, ?)",
            [
                (keep_id, index, json.dumps(record, ensure_ascii=False))
                for index, record in enumerate(originals)
            ],
        )
        connection.execute(
            f"DELETE FROM notes WHERE id IN ({','.join('?' for _ in source_ids)})", source_ids
        )
        merged_row = connection.execute("SELECT * FROM notes WHERE id = ?", (keep_id,)).fetchone()
        result_record = store._note(merged_row, connection)

    return {"record": result_record, "merged_ids": source_ids, "merged_sources": snapshots}


__all__ = ["find_groups", "mark_kept", "merge_records"]
