"""Person and project profiles assembled from linked memories."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from memory_hub.store import MemoryStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _strings(values: list[str] | tuple[str, ...] | None) -> list[str]:
    if values is None:
        return []
    return list(dict.fromkeys(value.strip() for value in values if value.strip()))


def _ids(values: list[int | str] | tuple[int | str, ...] | None) -> list[int]:
    if values is None:
        return []
    try:
        return list(dict.fromkeys(int(value) for value in values))
    except (TypeError, ValueError) as error:
        raise ValueError("memory IDs must be integers") from error


class ProfileStore:
    """Aggregate profiles while keeping manual profile details outside source records."""

    def __init__(self, db_path: str | Path | None = None):
        self.memories = MemoryStore(db_path)
        with self.memories._connection() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS profile_settings (
                       kind TEXT NOT NULL CHECK (kind IN ('person', 'project')),
                       canonical_key TEXT NOT NULL,
                       canonical_name TEXT NOT NULL,
                       aliases_json TEXT NOT NULL DEFAULT '[]',
                       pinned_json TEXT NOT NULL DEFAULT '[]',
                       hidden_json TEXT NOT NULL DEFAULT '[]',
                       corrections_json TEXT NOT NULL DEFAULT '{}',
                       updated_at TEXT NOT NULL,
                       PRIMARY KEY (kind, canonical_key)
                   )"""
            )

    def close(self) -> None:
        self.memories.close()

    @staticmethod
    def _tables(connection: sqlite3.Connection) -> set[str]:
        return {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }

    def _names(self, kind: str) -> list[str]:
        with self.memories._connection() as connection:
            tables = self._tables(connection)
            if kind == "person":
                names: list[str] = []
                if "people" in tables:
                    names.extend(
                        row["name"] for row in connection.execute("SELECT name FROM people")
                    )
                for row in connection.execute("SELECT people_json FROM notes"):
                    try:
                        names.extend(json.loads(row["people_json"] or "[]"))
                    except (TypeError, json.JSONDecodeError):
                        continue
                return list(
                    dict.fromkeys(
                        name.strip() for name in names if isinstance(name, str) and name.strip()
                    )
                )

            names = []
            if "projects" in tables:
                names.extend(row["name"] for row in connection.execute("SELECT name FROM projects"))
            names.extend(
                row["project"]
                for row in connection.execute(
                    "SELECT DISTINCT project FROM notes WHERE project IS NOT NULL"
                )
            )
            return list(dict.fromkeys(name.strip() for name in names if name.strip()))

    def _resolve(self, name: str, kind: str | None) -> tuple[str, str] | None:
        requested = name.strip()
        if not requested:
            return None
        kinds = [kind] if kind else ["person", "project"]
        for selected_kind in kinds:
            if selected_kind not in {"person", "project"}:
                raise ValueError("profile kind must be person or project")
            candidates = self._names(selected_kind)
            direct = next(
                (value for value in candidates if value.casefold() == requested.casefold()), None
            )
            if direct:
                return selected_kind, direct

            with self.memories._connection() as connection:
                rows = connection.execute(
                    "SELECT canonical_name, aliases_json, corrections_json FROM profile_settings WHERE kind = ?",
                    (selected_kind,),
                ).fetchall()
            for row in rows:
                try:
                    aliases = json.loads(row["aliases_json"])
                    corrections = json.loads(row["corrections_json"])
                except json.JSONDecodeError:
                    continue
                display_name = corrections.get("name")
                values = [*aliases, display_name]
                if any(
                    isinstance(value, str) and value.casefold() == requested.casefold()
                    for value in values
                ):
                    return selected_kind, row["canonical_name"]
        return None

    @staticmethod
    def _setting(connection: sqlite3.Connection, kind: str, canonical: str) -> dict[str, Any]:
        row = connection.execute(
            "SELECT * FROM profile_settings WHERE kind = ? AND canonical_key = ?",
            (kind, canonical.casefold()),
        ).fetchone()
        if row is None:
            return {
                "aliases": [],
                "pinned": [],
                "hidden": [],
                "corrections": {},
            }
        return {
            "aliases": json.loads(row["aliases_json"]),
            "pinned": json.loads(row["pinned_json"]),
            "hidden": json.loads(row["hidden_json"]),
            "corrections": json.loads(row["corrections_json"]),
        }

    def _all_memories(self, kind: str, canonical: str, aliases: list[str]) -> list[dict[str, Any]]:
        names = {canonical.casefold(), *(alias.casefold() for alias in aliases)}
        with self.memories._connection() as connection:
            tables = self._tables(connection)
            person_note_memory_ids: set[int] = set()
            if "person_notes" in tables and "memory_id" in {
                row["name"] for row in connection.execute("PRAGMA table_info(person_notes)")
            }:
                person_note_memory_ids = {
                    row["memory_id"]
                    for row in connection.execute(
                        "SELECT memory_id FROM person_notes WHERE memory_id IS NOT NULL"
                    )
                }
            rows = connection.execute("SELECT * FROM notes ORDER BY created_at, id").fetchall()
            records = []
            for row in rows:
                if int(row["id"]) in person_note_memory_ids:
                    continue
                record = MemoryStore._note(row, connection)
                linked_names = record["people"] if kind == "person" else record["projects"]
                if any(
                    isinstance(value, str) and value.casefold() in names for value in linked_names
                ):
                    record["source_ref"] = {
                        "label": f"Memory #{record['id']}",
                        "href": f"/records/{record['id']}",
                    }
                    records.append(record)
        return records

    def get(self, name: str, kind: str | None = None) -> dict[str, Any] | None:
        resolved = self._resolve(name, kind)
        if resolved is None:
            return None
        selected_kind, canonical = resolved
        with self.memories._connection() as connection:
            settings = self._setting(connection, selected_kind, canonical)

        all_memories = self._all_memories(selected_kind, canonical, settings["aliases"])
        hidden_ids = set(settings["hidden"])
        memories = [
            {**record, "pinned": int(record["id"]) in settings["pinned"]}
            for record in all_memories
            if int(record["id"]) not in hidden_ids
        ]
        tags = sorted({tag for record in memories for tag in record["tags"]}, key=str.casefold)
        profile_names = {canonical.casefold(), *(alias.casefold() for alias in settings["aliases"])}
        related_people = sorted(
            {
                person
                for record in memories
                for person in record["people"]
                if person.casefold() not in profile_names
            },
            key=str.casefold,
        )
        related_projects = sorted(
            {
                project
                for record in memories
                for project in record["projects"]
                if project.casefold() not in profile_names
            },
            key=str.casefold,
        )
        sources = [
            {
                "memory_id": record["id"],
                "href": record["source_ref"]["href"],
                "url": record["source_url"],
            }
            for record in memories
        ]
        pinned_ids = [
            identifier for identifier in settings["pinned"] if identifier not in hidden_ids
        ]
        summary = (
            f"{len(memories)} linked memor{'y' if len(memories) == 1 else 'ies'}"
            + (
                f" from {str(memories[0]['created_at'])[:10]} to {str(memories[-1]['created_at'])[:10]}"
                if memories
                else ""
            )
            + "."
        )
        profile: dict[str, Any] = {
            "kind": selected_kind,
            "canonical_name": canonical,
            "name": canonical,
            "aliases": settings["aliases"],
            "summary": summary,
            "tags": tags,
            "facts": memories,
            "memories": memories,
            "timeline": memories,
            "sources": sources,
            "related_people": related_people,
            "related_projects": related_projects,
            "pinned_memory_ids": pinned_ids,
            "hidden_memory_ids": settings["hidden"],
            "corrections": settings["corrections"],
        }
        for field, value in settings["corrections"].items():
            if field:
                profile[field] = value
        return profile

    def update(
        self,
        name: str,
        kind: str | None = None,
        *,
        aliases: list[str] | None = None,
        pinned: list[int | str] | None = None,
        hidden: list[int | str] | None = None,
        corrections: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        resolved = self._resolve(name, kind)
        if resolved is None:
            return None
        selected_kind, canonical = resolved
        with self.memories._connection() as connection:
            current = self._setting(connection, selected_kind, canonical)

        selected_aliases = current["aliases"] if aliases is None else _strings(aliases)
        selected_pinned = current["pinned"] if pinned is None else _ids(pinned)
        selected_hidden = current["hidden"] if hidden is None else _ids(hidden)
        selected_corrections = dict(current["corrections"])
        if corrections is not None:
            for field, value in corrections.items():
                if field not in {"name", "summary"}:
                    raise ValueError("profile corrections may target only name or summary")
                if value is None:
                    selected_corrections.pop(field, None)
                else:
                    selected_corrections[field] = value

        all_memories = self._all_memories(selected_kind, canonical, selected_aliases)
        known_ids = {int(record["id"]) for record in all_memories}
        unknown_ids = (set(selected_pinned) | set(selected_hidden)) - known_ids
        if unknown_ids:
            missing = ", ".join(str(identifier) for identifier in sorted(unknown_ids))
            raise ValueError(f"memory IDs are not linked to this profile: {missing}")
        selected_pinned = [
            identifier for identifier in selected_pinned if identifier not in selected_hidden
        ]

        with self.memories._connection() as connection:
            connection.execute(
                """INSERT INTO profile_settings
                   (kind, canonical_key, canonical_name, aliases_json, pinned_json,
                    hidden_json, corrections_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(kind, canonical_key) DO UPDATE SET
                     canonical_name = excluded.canonical_name,
                     aliases_json = excluded.aliases_json,
                     pinned_json = excluded.pinned_json,
                     hidden_json = excluded.hidden_json,
                     corrections_json = excluded.corrections_json,
                     updated_at = excluded.updated_at""",
                (
                    selected_kind,
                    canonical.casefold(),
                    canonical,
                    json.dumps(selected_aliases, ensure_ascii=False),
                    json.dumps(selected_pinned),
                    json.dumps(selected_hidden),
                    json.dumps(selected_corrections, ensure_ascii=False),
                    _now(),
                ),
            )
        return self.get(canonical, selected_kind)

    def export(
        self, name: str, kind: str | None = None, format: str = "markdown"
    ) -> str | dict[str, Any] | None:
        profile = self.get(name, kind)
        if profile is None:
            return None
        if format == "json":
            return profile
        if format != "markdown":
            raise ValueError("profile export format must be markdown or json")

        label = "Person" if profile["kind"] == "person" else "Project"
        lines = [f"# {label}: {profile['name']}", "", str(profile["summary"])]
        if profile.get("aliases"):
            lines.extend(("", f"Aliases: {', '.join(profile['aliases'])}"))
        if profile.get("tags"):
            lines.extend(("", f"Tags: {', '.join(profile['tags'])}"))
        for heading, key in (
            ("Related people", "related_people"),
            ("Related projects", "related_projects"),
        ):
            related = profile[key]
            if related:
                lines.extend(("", f"## {heading}", "", ", ".join(related)))
        pinned_ids = set(profile["pinned_memory_ids"])
        pinned = [record for record in profile["memories"] if record["id"] in pinned_ids]
        regular = [record for record in profile["memories"] if record["id"] not in pinned_ids]
        if pinned:
            lines.extend(("", "## Pinned facts"))
            lines.extend(self._markdown_memory(record) for record in pinned)
        lines.extend(("", "## Timeline"))
        if not regular and not pinned:
            lines.extend(("", "No linked memories."))
        else:
            lines.extend(self._markdown_memory(record) for record in regular)
        return "\n".join(lines).rstrip() + "\n"

    @staticmethod
    def _markdown_memory(record: dict[str, Any]) -> str:
        title = f" **{record['title']}**" if record.get("title") else ""
        content = " ".join(str(record["content"]).split())
        source = f"[Memory #{record['id']}]({record['source_ref']['href']})"
        if record.get("source_url"):
            source += f" · [Original source]({record['source_url']})"
        tags = f" · Tags: {', '.join(record['tags'])}" if record.get("tags") else ""
        return f"\n- {str(record['created_at'])[:10]} · {source}{title}: {content}{tags}"


__all__ = ["ProfileStore"]
