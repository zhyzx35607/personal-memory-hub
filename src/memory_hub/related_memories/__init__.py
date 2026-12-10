"""基于本地标题、正文和标签查找相关记忆。"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from memory_hub.store import MemoryStore

_ENGLISH_STOP_WORDS = {
    "about", "after", "also", "and", "are", "because", "been", "being", "but", "can",
    "could", "did", "does", "for", "from", "had", "has", "have", "how", "into", "its",
    "just", "more", "most", "not", "our", "out", "over", "same", "should", "some", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this", "those", "through",
    "under", "very", "was", "were", "what", "when", "where", "which", "while", "who", "will",
    "with", "would", "you", "your",
}
_CHINESE_STOP_WORDS = {
    "一个", "一些", "这个", "那个", "我们", "你们", "他们", "以及", "但是", "因为", "所以",
    "如果", "然后", "可以", "需要", "已经", "还是", "不是", "还有", "关于", "进行", "通过",
    "自己", "目前", "之前", "之后", "这里", "那里", "什么", "怎么", "为什么", "如何", "非常",
    "记录", "记忆", "想法", "内容", "事情", "项目", "工作", "问题", "相关", "一些", "很多",
}
_CJK_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_LATIN_WORD = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _terms(text: str) -> Counter[str]:
    """Split Latin text into words and Chinese text into useful character n-grams."""
    terms: Counter[str] = Counter()
    for word in _LATIN_WORD.findall(text.casefold()):
        if len(word) > 1 and word not in _ENGLISH_STOP_WORDS:
            terms[word] += 1
    for match in _CJK_RUN.finditer(text):
        run = match.group()
        if len(run) == 1:
            continue
        for width in (2, 3):
            for index in range(len(run) - width + 1):
                term = run[index:index + width]
                if term not in _CHINESE_STOP_WORDS:
                    terms[term] += 1
    return terms


def _features(note: dict[str, Any]) -> Counter[str]:
    features: Counter[str] = Counter()
    title = str(note.get("title") or "")
    content = str(note.get("content") or "")
    for term, count in _terms(title).items():
        features[term] += 2.5 * min(count, 3)
    for term, count in _terms(content).items():
        features[term] += min(count, 4)
    for tag in note.get("tags", []):
        features[f"tag:{str(tag).casefold()}"] += 4.0
    return features


def _shared_chinese_phrases(first_text: str, second_text: str, shared: set[str]) -> list[str]:
    phrases: set[str] = set()
    for match in _CJK_RUN.finditer(first_text):
        run = match.group()
        start = 0
        while start < len(run):
            if run[start:start + 2] not in shared:
                start += 1
                continue
            end = start + 2
            while end < len(run) and run[end - 1:end + 1] in shared:
                end += 1
            phrase = run[start:end]
            if len(phrase) >= 2 and phrase in second_text and phrase not in _CHINESE_STOP_WORDS:
                phrases.add(phrase)
            start = end - 1
    return sorted(phrases, key=lambda value: (-len(value), value))


class RelatedMemoryStore:
    """Calculate related memories locally and remember per-page hidden entries."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        memory_store: MemoryStore | None = None,
    ):
        self._owns_memory_store = memory_store is None
        self.memories = memory_store or MemoryStore(db_path)
        self.db_path = self.memories.db_path
        with self.memories._connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS hidden_related_memories (
                    memory_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    related_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                    hidden_at TEXT NOT NULL,
                    PRIMARY KEY (memory_id, related_id),
                    CHECK (memory_id <> related_id)
                )"""
            )

    def close(self) -> None:
        """Close the SQLite connection when this object owns it."""
        if self._owns_memory_store:
            self.memories.close()

    def list_for(self, memory_id: int | str, limit: int = 5) -> list[dict[str, Any]]:
        """Return locally ranked related records with concise evidence summaries."""
        try:
            source_id = int(memory_id)
        except (TypeError, ValueError):
            return []
        if source_id < 1 or not 1 <= limit <= 50:
            return []
        with self.memories._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM notes WHERE id <> ? ORDER BY created_at DESC, id DESC",
                (source_id,),
            ).fetchall()
            source_row = connection.execute("SELECT * FROM notes WHERE id = ?", (source_id,)).fetchone()
            if source_row is None:
                return []
            hidden_ids = {
                int(row["related_id"])
                for row in connection.execute(
                    "SELECT related_id FROM hidden_related_memories WHERE memory_id = ?",
                    (source_id,),
                )
            }
            source_note = self.memories._note(source_row, connection)
            candidates = [
                self.memories._note(row, connection)
                for row in rows
                if int(row["id"]) not in hidden_ids
            ]

        source_features = _features(source_note)
        if not source_features:
            return []
        candidate_features = [_features(note) for note in candidates]
        document_frequency: Counter[str] = Counter()
        for features in candidate_features:
            document_frequency.update(features.keys())
        document_count = len(candidates) + 1
        source_norm = math.sqrt(sum(
            (weight * (1.0 + math.log((document_count + 1) / (document_frequency[term] + 1)))) ** 2
            for term, weight in source_features.items()
        ))
        if source_norm == 0:
            return []

        ranked: list[dict[str, Any]] = []
        source_text = f"{source_note.get('title') or ''}\n{source_note.get('content') or ''}"
        source_tags = {str(tag).casefold() for tag in source_note.get("tags", [])}
        for note, features in zip(candidates, candidate_features):
            shared = source_features.keys() & features.keys()
            if not shared:
                continue
            idf = {
                term: 1.0 + math.log((document_count + 1) / (document_frequency[term] + 1))
                for term in shared
            }
            dot = sum(source_features[term] * features[term] * idf[term] ** 2 for term in shared)
            candidate_norm = math.sqrt(sum(
                (weight * (1.0 + math.log((document_count + 1) / (document_frequency[term] + 1)))) ** 2
                for term, weight in features.items()
            ))
            score = dot / (source_norm * candidate_norm) if candidate_norm else 0.0
            shared_tags = sorted(source_tags & {str(tag).casefold() for tag in note.get("tags", [])})
            shared_terms = {term for term in shared if not term.startswith("tag:")}
            candidate_text = f"{note.get('title') or ''}\n{note.get('content') or ''}"
            phrases = _shared_chinese_phrases(source_text, candidate_text, shared_terms)
            words = sorted(
                (term for term in shared_terms if not _CJK_RUN.fullmatch(term)),
                key=lambda term: (-idf.get(term, 0), term),
            )[:3]
            evidence = [*shared_tags[:2], *phrases[:2], *words[:2]]
            if not evidence or score < 0.08:
                continue
            title = note.get("title") or next(
                iter(str(note.get("content") or "").splitlines()),
                "",
            )[:80] or f"记忆 #{note['id']}"
            if shared_tags:
                summary = f"共同标签：{'、'.join(shared_tags[:2])}"
                if phrases:
                    summary += f"；共同内容：{'、'.join(phrases[:2])}"
            elif phrases:
                summary = f"共同内容：{'、'.join(phrases[:2])}"
            else:
                summary = f"共同关键词：{'、'.join(words[:3])}"
            ranked.append({
                "id": note["id"],
                "title": title,
                "content": note["content"],
                "created_at": note["created_at"],
                "tags": note["tags"],
                "record_type": note["record_type"],
                "score": round(score, 4),
                "match_summary": summary,
                "matched_tags": shared_tags,
                "matched_terms": [*phrases[:3], *words[:3]],
            })
        ranked.sort(key=lambda note: (note["score"], note["created_at"], note["id"]), reverse=True)
        return ranked[:limit]

    def hide(self, memory_id: int | str, related_id: int | str) -> bool:
        """Hide one recommendation from the selected memory's page."""
        try:
            source_id, target_id = int(memory_id), int(related_id)
        except (TypeError, ValueError):
            return False
        if source_id < 1 or target_id < 1 or source_id == target_id:
            return False
        with self.memories._connection() as connection:
            cursor = connection.execute(
                """INSERT OR IGNORE INTO hidden_related_memories(memory_id, related_id, hidden_at)
                   SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM notes WHERE id = ?)
                   AND EXISTS (SELECT 1 FROM notes WHERE id = ?)""",
                (source_id, target_id, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 source_id, target_id),
            )
            return cursor.rowcount > 0

    def unhide(self, memory_id: int | str, related_id: int | str) -> bool:
        """Restore a previously hidden recommendation."""
        try:
            source_id, target_id = int(memory_id), int(related_id)
        except (TypeError, ValueError):
            return False
        if source_id < 1 or target_id < 1 or source_id == target_id:
            return False
        with self.memories._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM hidden_related_memories WHERE memory_id = ? AND related_id = ?",
                (source_id, target_id),
            )
            return cursor.rowcount > 0


__all__ = ["RelatedMemoryStore"]
