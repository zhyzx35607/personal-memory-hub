from __future__ import annotations

from pathlib import Path

import pytest

from memory_hub.people import PeopleStore
from memory_hub.profiles import ProfileStore
from memory_hub.projects import ProjectStore
from memory_hub.store import MemoryStore


def test_person_profile_aliases_pins_hides_and_corrects_without_editing_memory(
    tmp_path: Path,
) -> None:
    database = tmp_path / "profiles.sqlite3"
    memories = MemoryStore(database)
    note = memories.add(
        "Ada led the design review.",
        title="Design review",
        tags=["Research"],
        people=["Ada Chen"],
        source_url="https://example.org/review",
    )
    person_store = PeopleStore(database)
    person = person_store.add("Ada Chen")
    person_store.note(person["id"], "The team met after the review.", memory_ids=[note["id"]])
    project_store = ProjectStore(database)
    project = project_store.create("Memory Hub")
    project_store.link(project["id"], note["id"], "decision")
    profiles = ProfileStore(database)

    profile = profiles.update(
        "Ada Chen",
        "person",
        aliases=["A. Chen"],
        pinned=[note["id"]],
        corrections={"name": "Ada C.", "summary": "Research lead at the design review."},
    )

    assert profile is not None
    assert profile["name"] == "Ada C."
    assert profile["summary"] == "Research lead at the design review."
    assert profile["facts"][0]["id"] == note["id"]
    assert profile["facts"][0]["pinned"] is True
    assert profile["facts"][0]["source_ref"]["href"] == f"/records/{note['id']}"
    assert profile["related_projects"] == ["Memory Hub"]
    assert profiles.get("A. Chen", "person")["canonical_name"] == "Ada Chen"
    with pytest.raises(ValueError, match="only name or summary"):
        profiles.update("Ada Chen", "person", corrections={"facts": []})

    hidden = profiles.update("Ada Chen", "person", hidden=[note["id"]])
    assert hidden is not None
    assert hidden["facts"] == []
    assert hidden["hidden_memory_ids"] == [note["id"]]
    assert memories.get(note["id"])["content"] == "Ada led the design review."
    profiles.close()
    project_store.close()
    person_store.close()
    memories.close()


def test_project_profile_aggregates_links_and_exports_sources(tmp_path: Path) -> None:
    database = tmp_path / "project-profile.sqlite3"
    memories = MemoryStore(database)
    note = memories.add(
        "Ship the first release to existing customers.",
        title="Launch scope",
        tags=["launch", "decision"],
        people=["Ada Chen"],
        source_url="https://example.org/launch",
    )
    projects = ProjectStore(database)
    project = projects.create("Customer launch")
    projects.link(project["id"], note["id"], "decision")
    profiles = ProfileStore(database)

    profile = profiles.get("Customer launch", "project")
    markdown = profiles.export("Customer launch", "project", format="markdown")

    assert profile is not None
    assert profile["tags"] == ["decision", "launch"]
    assert profile["related_people"] == ["Ada Chen"]
    assert profile["sources"][0]["url"] == "https://example.org/launch"
    assert isinstance(markdown, str)
    assert f"[Memory #{note['id']}](/{'records'}/{note['id']})" in markdown
    assert "https://example.org/launch" in markdown
    profiles.close()
    projects.close()
    memories.close()
