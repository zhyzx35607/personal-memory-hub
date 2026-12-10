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

from memory_hub.store import MemoryStore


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


def _matches_query(record: dict[str, object], q: str) -> bool:
    if not q:
        return True
    text = " ".join((str(record.get("title") or ""), str(record.get("content") or ""))).casefold()
    query_terms = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", q.casefold())
    return bool(query_terms) and all(term in text for term in query_terms)


def _matches_tag(record: dict[str, object], tag: str) -> bool:
    return not tag or tag.casefold() in {
        str(value).casefold() for value in record.get("tags", []) or []
    }


def _snippet(record: dict[str, object], other_tokens: Counter[str]) -> str:
    content = str(record.get("content") or "")
    title = str(record.get("title") or "")
    candidates = [
        part.strip()
        for part in re.split(r"(?<=[.!?。！？])\s*|[\r\n]+", content)
        if part.strip()
    ]
    if title:
        candidates.append(title)
    if not candidates:
        candidates = [content or title]

    def rank(candidate: str) -> tuple[float, int, int]:
        tokens = _tokens({"title": "", "content": candidate})
        overlap = sum(min(count, other_tokens.get(token, 0)) for token, count in tokens.items())
        return overlap / math.sqrt(max(1, len(candidate))), overlap, -len(candidate)

    selected = max(candidates, key=rank)
    if len(selected) > 180:
        source = selected
        common = sorted(
            (token for token in other_tokens if token in source.casefold()),
            key=len,
            reverse=True,
        )
        position = source.casefold().find(common[0]) if common else 0
        start = max(0, position - 55)
        start = min(start, len(source) - 180)
        selected = ("…" if start else "") + source[start:start + 180].strip()
        if start + 180 < len(source):
            selected += "…"
    return selected


def find_groups(
    store: MemoryStore,
    threshold: float = 0.48,
    q: str | None = None,
    tag: str | None = None,
) -> list[dict[str, object]]:
    """Return similar note pairs with complete source and record details."""
    if not 0 <= threshold <= 1:
        raise ValueError("相似度阈值必须在 0 到 1 之间")
    query = (q or "").strip()
    selected_tag = (tag or "").strip()
    with store._connection() as connection:
        _ensure_schema(connection)
        rows = connection.execute("SELECT * FROM notes WHERE record_type = 'note' ORDER BY id").fetchall()
        records = [store._note(row, connection) for row in rows]
        token_sets = [_tokens(record) for record in records]
        count = len(records)
        document_frequency = Counter(
            token for tokens in token_sets for token in tokens
        )
        idf = {
            token: math.log(1 + count / (1 + frequency)) + 1
            for token, frequency in document_frequency.items()
        }
        reviewed = {
            row["group_key"]
            for row in connection.execute("SELECT group_key FROM duplicate_review_decisions")
        }

    groups: list[dict[str, object]] = []
    for left_index, right_index in combinations(range(count), 2):
        left = records[left_index]
        right = records[right_index]
        if query and not (
            _matches_query(left, query) or _matches_query(right, query)
        ):
            continue
        if selected_tag and not (
            _matches_tag(left, selected_tag) or _matches_tag(right, selected_tag)
        ):
            continue
        key = _group_key((int(left["id"]), int(right["id"])))
        if key in reviewed:
            continue
        score = _similarity(token_sets[left_index], token_sets[right_index], idf)
        if score >= threshold:
            groups.append({
                "id": f"{left['id']}-{right['id']}",
                "score": round(score, 4),
                "records": [left, right],
                "snippet_left": _snippet(left, token_sets[right_index]),
                "snippet_right": _snippet(right, token_sets[left_index]),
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
