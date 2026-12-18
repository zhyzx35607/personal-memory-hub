import os
import subprocess
import sys
from pathlib import Path

from memory_hub.cli import main
from memory_hub.store import MemoryStore

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    database: Path,
    *arguments: str,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    return subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        input=input_text,
        capture_output=True,
        check=False,
    )


def test_confirmed_export_writes_markdown_with_source_and_stable_id(
    tmp_path: Path,
) -> None:
    database = tmp_path / "confirmed-export.sqlite3"
    destination = tmp_path / "confirmed.md"
    record = MemoryStore(database).add(
        "Keep the deployment checklist with its source metadata.",
        title="Deployment checklist",
        source_url="https://example.com/releases/checklist",
    )

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--out",
        str(destination),
        "--confirm",
        input_text="y\n",
    )

    assert exported.returncode == 0, exported.stderr
    assert "确认写入该 Markdown 文件" in exported.stdout
    assert destination.is_file()
    markdown = destination.read_text(encoding="utf-8")
    assert f"**ID:** {record['id']}" in markdown
    assert r"https://example\.com/releases/checklist" in markdown
    assert record["content"] in markdown


def test_rejected_confirmed_export_does_not_write_file(tmp_path: Path) -> None:
    database = tmp_path / "rejected-export.sqlite3"
    destination = tmp_path / "rejected.md"
    store = MemoryStore(database)
    record = store.add("Do not export before approval.", title="Pending approval")
    store.close()

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--out",
        str(destination),
        "--confirm",
        input_text="n\n",
    )

    assert exported.returncode == 0, exported.stderr
    assert "已取消导出；未写入文件。" in exported.stdout
    assert not destination.exists()


def test_rejected_confirmed_export_preserves_existing_file(tmp_path: Path) -> None:
    database = tmp_path / "existing-export.sqlite3"
    destination = tmp_path / "existing.md"
    record = MemoryStore(database).add("Keep the prior export intact.", title="Existing export")
    destination.write_text("prior content\n", encoding="utf-8")

    exported = run_cli(
        database,
        "export",
        "--id",
        str(record["id"]),
        "--out",
        str(destination),
        "--confirm",
        input_text="n\n",
    )

    assert exported.returncode == 0, exported.stderr
    assert destination.read_text(encoding="utf-8") == "prior content\n"


def test_confirmed_export_rechecks_database_alias_before_writing(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    database = tmp_path / "late-alias.sqlite3"
    destination = tmp_path / "late-alias.md"
    record = MemoryStore(database).add("Protect the database from path swaps.", title="Safe")
    destination.write_text("temporary target\n", encoding="utf-8")

    def swap_target_for_database(prompt: str) -> str:
        destination.unlink()
        destination.symlink_to(database)
        return "y"

    monkeypatch.setattr("builtins.input", swap_target_for_database)
    result = main(
        [
            "--db",
            str(database),
            "export",
            "--id",
            str(record["id"]),
            "--out",
            str(destination),
            "--confirm",
        ]
    )

    assert result == 2
    assert "不能与 SQLite 数据库相同" in capsys.readouterr().err
    assert MemoryStore(database).get(record["id"])["content"] == record["content"]


def test_confirmed_export_with_no_matches_reports_chinese_message_without_file(
    tmp_path: Path,
) -> None:
    database = tmp_path / "empty-export.sqlite3"
    destination = tmp_path / "empty.md"
    MemoryStore(database).add("An unrelated note.", title="Unrelated")

    exported = run_cli(
        database,
        "export",
        "不存在的关键词",
        "--out",
        str(destination),
        "--confirm",
        input_text="y\n",
    )

    assert exported.returncode == 0, exported.stderr
    assert "没有找到符合条件的记忆。" in exported.stderr
    assert "筛选结果为空，未创建导出文件。" in exported.stdout
    assert not destination.exists()


def test_confirmed_filtered_export_previews_and_writes_all_matches(
    tmp_path: Path,
) -> None:
    database = tmp_path / "all-confirmed-matches.sqlite3"
    destination = tmp_path / "all-matches.md"
    store = MemoryStore(database)
    for index in range(501):
        store.add(
            f"shared confirmation phrase {index}",
            title=f"Shared memory {index}",
            tags=["shared"],
        )
    store.close()

    exported = run_cli(
        database,
        "export",
        "shared confirmation phrase",
        "--tag",
        "shared",
        "--out",
        str(destination),
        "--confirm",
        input_text="y\n",
    )

    assert exported.returncode == 0, exported.stderr
    assert "导出预览：共 501 条记忆" in exported.stdout
    assert exported.stdout.count("  稳定 ID：#") == 501
    assert destination.read_text(encoding="utf-8").count("- **ID:**") == 501
