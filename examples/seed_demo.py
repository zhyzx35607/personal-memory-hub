"""Create the bundled demo database used in the search walkthrough."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from memory_hub.store import MemoryStore


def seed(database: Path) -> None:
    if database.exists():
        raise FileExistsError(f"refusing to overwrite {database}")
    database.parent.mkdir(parents=True, exist_ok=True)
    store = MemoryStore(database)
    records = [
        store.add(
            "Inbox: confirm the demo launch review with Ada.",
            tags=["inbox", "launch"],
            people=["Ada Lovelace"],
            project="demo",
            record_type="inbox",
        ),
        store.add(
            "Launch decision: ship the demo on Friday after review.",
            title="Demo launch decision",
            tags=["decision", "release"],
            people=["Ada Lovelace"],
            project="demo",
            source_url="https://example.com/demo/launch-review",
        ),
        store.add(
            "Launch decision: keep rollout paused until access checks pass.",
            title="Rollout follow-up",
            tags=["decision"],
            people=["Morgan Yu"],
            project="demo",
        ),
        store.add(
            "Launch decision: ship alpha after the demo.",
            project="alpha",
            people=["Riley Chen"],
        ),
    ]
    dates = [
        "2025-03-05T08:30:00+00:00",
        "2025-03-05T10:00:00+00:00",
        "2025-03-06T09:15:00+00:00",
        "2025-03-07T14:00:00+00:00",
    ]
    with sqlite3.connect(database) as connection:
        connection.executemany(
            "UPDATE notes SET created_at = ? WHERE id = ?",
            [(created_at, record["id"]) for record, created_at in zip(records, dates, strict=True)],
        )
    store.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "database", nargs="?", type=Path,
        default=Path(__file__).with_name("demo.sqlite3"),
    )
    args = parser.parse_args()
    seed(args.database)
    print(f"Seeded {args.database}")


if __name__ == "__main__":
    main()
