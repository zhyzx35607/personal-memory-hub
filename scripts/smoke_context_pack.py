#!/usr/bin/env python3
"""Smoke-check context-pack preview and export through the CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"CLI command failed: {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def main() -> int:
    keyword = "context-pack-smoke-cedar-742"
    title = "Context pack smoke sample"
    content = f"Keep the complete body for {keyword} in the exported pack."
    source_url = "https://example.test/context-pack-smoke"
    source_line = (
        "- **来源（网址）：** "
        + source_url.replace(".", r"\.").replace("-", r"\-")
    )

    with tempfile.TemporaryDirectory(prefix="memory-context-pack-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memories.sqlite3"
        output = temporary_path / "context-pack.md"

        added = run_cli(
            database,
            "add",
            content,
            "--title",
            title,
            "--source-url",
            source_url,
            "--json",
        )
        memory_id = int(json.loads(added.stdout)["id"])

        preview = run_cli(database, "memory", "pack", "--keyword", keyword)
        for expected in (title, f"- **ID：** {memory_id}", source_line, content):
            if expected not in preview.stdout:
                raise AssertionError(f"Preview omitted {expected!r}:\n{preview.stdout}")

        run_cli(
            database,
            "memory",
            "pack",
            "--keyword",
            keyword,
            "--out",
            str(output),
        )
        exported = output.read_text(encoding="utf-8")
        for expected in (title, f"- **ID：** {memory_id}", source_line, content):
            if expected not in exported:
                raise AssertionError(f"Export omitted {expected!r}:\n{exported}")

        empty = run_cli(database, "memory", "pack", "--keyword", "no-such-pack-smoke-hit")
        if "没有找到符合条件的记忆。" not in empty.stdout:
            raise AssertionError(f"Empty search omitted its notice:\n{empty.stdout}")

    print("Context-pack smoke passed against the CLI and temporary SQLite database.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
