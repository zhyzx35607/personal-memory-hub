"""Exercise the seeded search-to-profile-to-export workflow through the CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_seeded_search_to_profile_export(tmp_path: Path) -> None:
    database = tmp_path / "demo.sqlite3"
    shutil.copy2(ROOT / "examples" / "demo.sqlite3", database)

    search = _cli(database, "search", "Ada Chen", "--person", "Ada Chen", "--json")
    assert search.returncode == 0, search.stderr
    results = json.loads(search.stdout)
    assert len(results) == 2
    assert {item["title"] for item in results} == {
        "Profile launch review",
        "Profile briefing owner",
    }
    assert all(item["source_url"] for item in results)
    assert all(item["source_action"]["href"].startswith("/records/") for item in results)

    export = tmp_path / "ada.md"
    profile = _cli(database, "profile", "--name", "Ada Chen", "--export", str(export))
    assert profile.returncode == 0, profile.stderr
    markdown = export.read_text(encoding="utf-8")
    assert "# Person: Ada Chen" in markdown
    assert "Profile launch review" in markdown
    assert "Profile briefing owner" in markdown
    assert "https://example.com/meetings/profile-launch-review" in markdown
    assert "https://example.com/notes/profile-briefing-owner" in markdown
    assert "Jordan Lee" in markdown
    assert "Memory Profiles" in markdown
