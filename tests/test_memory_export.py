import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from memory_hub.people import PeopleStore
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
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


def test_export_by_id_writes_markdown_with_source_and_special_characters(
    tmp_path: Path,
) -> None:
    database = tmp_path / "memories.sqlite3"
    destination = tmp_path / "by-id.md"
    record = MemoryStore(database).add(
        '人工智能方案：**加粗**、`代码`、[链接](https://例子.test/?a=1&b="二")，以及\\换行。\n'
        'JSON 字符：{"键": ["值", true]}。',
        title="研究计划 [草稿] | #1",
        tags=["研究", "人工智能"],
        source_url="https://example.com/research?a=1&b=%22two%22",
        created_at="2024-06-15T10:20:30+08:00",
    )

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--format",
        "markdown",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert r"研究计划 \[草稿\] \| \#1" in markdown
    assert record["content"] in markdown
    assert r"https://example\.com/research?a=1&b=%22two%22" in markdown
    assert r"2024\-06\-15T10:20:30\+08:00" in markdown
    assert "研究" in markdown


def test_export_by_id_person_filter_matches_linked_display_names_and_aliases(
    tmp_path: Path,
) -> None:
    database = tmp_path / "linked-person.sqlite3"
    memories = MemoryStore(database)
    record = memories.add("Renewal plan for the next review.", title="Renewal plan")
    people = PeopleStore(database)
    person = people.add("Morgan Chen", display_name="Morgan", aliases=["Mo"])
    people.link_memory(person["id"], record["id"])

    for name in ("Morgan", "Mo"):
        destination = tmp_path / f"export-{name}.md"
        exported = run_cli(
            database,
            "export",
            "--id",
            str(record["id"]),
            "--person",
            name,
            "--out",
            str(destination),
        )

        assert exported.returncode == 0, exported.stderr
        markdown = destination.read_text(encoding="utf-8")
        assert "## Renewal plan" in markdown
        assert record["content"] in markdown

    people.close()
    memories.close()


def test_export_preserves_each_available_source_field(tmp_path: Path) -> None:
    database = tmp_path / "conversation-sources.sqlite3"
    destination = tmp_path / "conversation.md"
    record = MemoryStore(database).add(
        "A useful conversation excerpt.",
        title="Conversation excerpt",
        record_type="conversation",
        source_file="chat-export.json",
        source_conversation_id="conversation-42",
        source_conversation_branch="branch-2",
    )

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    assert "chat\\-export\\.json" in markdown
    assert "conversation\\-42" in markdown
    assert "branch\\-2" in markdown


def test_filtered_export_json_preserves_records_and_empty_result(tmp_path: Path) -> None:
    database = tmp_path / "memories.sqlite3"
    store = MemoryStore(database)
    included = store.add(
        '人工智能 复盘：标题里的 "引号"、反斜杠 \\ 和 Markdown **标记**。',
        title='复盘 "甲" {版本: 1}',
        tags=["研究", "中文"],
        source_url="https://example.com/人工智能?topic=研究&quote=%22",
        created_at="2024-06-15T10:20:30+08:00",
    )
    store.add(
        "人工智能 复盘但标签不符。",
        tags=["随手记"],
        source_url="https://example.com/wrong-tag",
        created_at="2024-06-15T12:00:00+08:00",
    )
    store.add(
        "人工智能 复盘但日期较晚。",
        tags=["研究"],
        source_url="https://example.com/after-range",
        created_at="2024-07-01T00:00:00+08:00",
    )
    store.add(
        "别的主题复盘。",
        tags=["研究"],
        source_url="https://example.com/wrong-keyword",
        created_at="2024-06-20T00:00:00+08:00",
    )
    destination = tmp_path / "filtered.json"

    exported = run_cli(
        database,
        "export",
        "人工智能",
        "--tag",
        "研究",
        "--after",
        "2024-06-01",
        "--before",
        "2024-06-30",
        "--format",
        "json",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert len(payload) == 1
    exported_record = payload[0]
    assert exported_record["id"] == included["id"]
    assert exported_record["title"] == included["title"]
    assert exported_record["content"] == included["content"]
    assert exported_record["tags"] == ["中文", "研究"]
    assert exported_record["source"] == included["source_url"]
    assert exported_record["created_at"] == "2024-06-15T10:20:30+08:00"

    empty_destination = tmp_path / "empty.json"
    empty = run_cli(
        database,
        "export",
        "不存在的关键词",
        "--format",
        "json",
        "--out",
        str(empty_destination),
    )

    assert empty.returncode == 0, empty.stderr
    assert json.loads(empty_destination.read_text(encoding="utf-8")) == []


def _add_filtered_export_fixtures(database: Path) -> dict[str, int]:
    store = MemoryStore(database)
    selected = store.add(
        "Quarterly plan for the Orion launch.",
        title="Orion quarterly plan",
        tags=["planning"],
        people=["Ada Chen"],
        project="Orion",
        record_type="bookmark",
        source_url="https://example.test/orion-plan",
        folder_path="Work/Research/Planning",
        created_at="2024-06-15T10:20:30+08:00",
    )
    wrong_person = store.add(
        "Quarterly plan for the Orion launch.",
        title="Wrong person",
        tags=["planning"],
        people=["Grace Lee"],
        project="Orion",
        record_type="bookmark",
        folder_path="Work/Research/Planning",
        created_at="2024-06-15T10:20:30+08:00",
    )
    wrong_project = store.add(
        "Quarterly plan for the Orion launch.",
        title="Wrong project",
        tags=["planning"],
        people=["Ada Chen"],
        project="Apollo",
        record_type="bookmark",
        folder_path="Work/Research/Planning",
        created_at="2024-06-15T10:20:30+08:00",
    )
    wrong_folder = store.add(
        "Quarterly plan for the Orion launch.",
        title="Wrong folder",
        tags=["planning"],
        people=["Ada Chen"],
        project="Orion",
        record_type="bookmark",
        folder_path="Personal/Planning",
        created_at="2024-06-15T10:20:30+08:00",
    )
    return {
        "selected": int(selected["id"]),
        "wrong_person": int(wrong_person["id"]),
        "wrong_project": int(wrong_project["id"]),
        "wrong_folder": int(wrong_folder["id"]),
    }


def test_filtered_cli_export_supports_people_projects_and_folders(tmp_path: Path) -> None:
    database = tmp_path / "entity-filters.sqlite3"
    expected = _add_filtered_export_fixtures(database)
    destination = tmp_path / "filtered.md"

    exported = run_cli(
        database,
        "export",
        "quarterly plan",
        "--tag",
        "planning",
        "--person",
        "Ada Chen",
        "--project",
        "Orion",
        "--folder",
        "Work/Research",
        "--after",
        "2024-06-01",
        "--before",
        "2024-06-30",
        "--out",
        str(destination),
    )

    assert exported.returncode == 0, exported.stderr
    markdown = destination.read_text(encoding="utf-8")
    exported_ids = [
        int(line.removeprefix("- **ID:** "))
        for line in markdown.splitlines()
        if line.startswith("- **ID:** ")
    ]
    assert exported_ids == [expected["selected"]]


def test_mcp_can_export_filtered_memories_as_markdown_and_json(tmp_path: Path) -> None:
    database = tmp_path / "mcp-export.sqlite3"
    expected = _add_filtered_export_fixtures(database)
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def exercise() -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "memory_hub", "--db", str(database), "mcp"],
            env=environment,
        )
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                arguments = {
                    "query": "quarterly plan",
                    "tags": ["planning"],
                    "person": "Ada Chen",
                    "project": "Orion",
                    "folder": "Work/Research",
                    "after": "2024-06-01",
                    "before": "2024-06-30",
                    "ids": list(expected.values()),
                }
                markdown = await session.call_tool("export_memories", arguments)
                assert markdown.content[0].text.startswith("# Memory Export")
                markdown_ids = [
                    int(line.removeprefix("- **ID:** "))
                    for line in markdown.content[0].text.splitlines()
                    if line.startswith("- **ID:** ")
                ]
                assert markdown_ids == [expected["selected"]]

                json_result = await session.call_tool(
                    "export_memories", {**arguments, "format": "json"}
                )
                records = json.loads(json_result.content[0].text)
                assert [record["id"] for record in records] == [expected["selected"]]

    asyncio.run(exercise())
