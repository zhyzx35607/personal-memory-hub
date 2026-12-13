import json
import os
import subprocess
import sys
from pathlib import Path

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
