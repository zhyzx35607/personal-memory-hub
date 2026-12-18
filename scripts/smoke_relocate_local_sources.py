"""Exercise local source relocation through real CLI subprocesses."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SEARCH_TOKEN = "LocalSourceRelocationSmoke2026"
CREATED_AT = "2024-03-04T05:06:07+00:00"
WEB_SOURCE = "https://example.test/relocation-source"


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n{result.stdout}{result.stderr}"
        )
    return result.stdout


def database_snapshot(
    database: Path,
) -> tuple[
    tuple[tuple[object, ...], ...],
    tuple[str, ...],
    dict[str, tuple[tuple[object, ...], ...]],
]:
    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
            )
        )
        note_columns = tuple(str(row[1]) for row in connection.execute("PRAGMA table_info(notes)"))
        table_names = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        tables = {}
        for (table_name,) in table_names:
            quoted_name = str(table_name).replace('"', '""')
            rows = connection.execute(f'SELECT * FROM "{quoted_name}"').fetchall()
            tables[table_name] = tuple(sorted((tuple(row) for row in rows), key=repr))
        return schema, note_columns, tables
    finally:
        connection.close()


def escape_markdown(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>])", r"\\\1", value)


def archive_record(
    archive_id: int, title: str, source_file: Path, *, source_url: str | None = None
) -> str:
    lines = [
        f"## {escape_markdown(title)}",
        "",
        f"- **ID:** {archive_id}",
        f"- **Created:** {escape_markdown(CREATED_AT)}",
        "- **Tags:** relocation, preserve",
        f"- **Source file:** {escape_markdown(str(source_file))}",
    ]
    if source_url is not None:
        lines.append(f"- **Source URL:** {escape_markdown(source_url)}")
    lines.extend(("", "### Content", "", f"Preserve the content of {title}.", ""))
    return "\n".join(lines)


def main() -> int:
    with TemporaryDirectory(prefix="memory-hub-relocation-") as temporary_directory:
        workspace = Path(temporary_directory)
        database = workspace / "memory.sqlite3"
        old_root = workspace / "old-library"
        new_root = workspace / "new-library"
        (old_root / "nested").mkdir(parents=True)
        (new_root / "nested").mkdir(parents=True)
        ready_source = old_root / "nested" / "ready.md"
        ready_source.write_text(
            f"# Ready relative source\n\nKeep this imported content: {SEARCH_TOKEN}.\n",
            encoding="utf-8",
        )
        (old_root / "nested" / "missing.md").write_text(
            "# Missing destination\n\nKeep this relative source unchanged.\n",
            encoding="utf-8",
        )
        ready_target = new_root / "nested" / "ready.md"
        ready_target.write_text(ready_source.read_text(encoding="utf-8"), encoding="utf-8")
        absolute_target = new_root / "nested" / "absolute.md"
        absolute_target.write_text("Moved historical source.\n", encoding="utf-8")

        imported = json.loads(
            run_cli(database, "import-markdown", str(old_root), "--yes", "--json")
        )
        assert len(imported) == 2 and not any(record.get("error") for record in imported)
        relative_ids = {record["source_file"]: int(record["id"]) for record in imported}
        assert set(relative_ids) == {"nested/ready.md", "nested/missing.md"}
        ready_id = relative_ids["nested/ready.md"]
        missing_id = relative_ids["nested/missing.md"]
        single_source = old_root / "single.md"
        single_source.write_text(
            "# Single file source\n\n保留单文件导入产生的 basename 来源。\n",
            encoding="utf-8",
        )
        single_target = new_root / "single.md"
        single_target.write_text(single_source.read_text(encoding="utf-8"), encoding="utf-8")
        single_import = json.loads(
            run_cli(database, "import-markdown", str(single_source), "--yes", "--json")
        )
        assert len(single_import) == 1 and not single_import[0].get("error")
        assert single_import[0]["source_file"] == single_source.name == "single.md"
        single_id = int(single_import[0]["id"])

        outside_source = workspace / "old-library-archive" / "outside.md"
        outside_target = workspace / "new-library-archive" / "outside.md"
        for path in (outside_source, outside_target):
            path.parent.mkdir()
            path.write_text("A shared string prefix is not a descendant.\n", encoding="utf-8")
        unrelated_source = workspace / "unrelated" / "other.md"
        unrelated_source.parent.mkdir()
        unrelated_source.write_text("Unrelated source.\n", encoding="utf-8")
        absolute_source = old_root / "nested" / "absolute.md"
        archive = workspace / "historical-sources.md"
        archive.write_text(
            "# Memory Export\n\n"
            + "\n".join(
                (
                    archive_record(101, "Absolute historical source", absolute_source),
                    archive_record(102, "Outside shared prefix", outside_source),
                    archive_record(103, "Unrelated source", unrelated_source),
                    archive_record(
                        104, "Web source takes precedence", absolute_source, source_url=WEB_SOURCE
                    ),
                )
            ),
            encoding="utf-8",
        )
        historical = json.loads(
            run_cli(database, "import-markdown-archive", str(archive), "--json")
        )
        assert historical["added"] == 4
        historical_ids = {record["title"]: int(record["id"]) for record in historical["records"]}
        absolute_id = historical_ids["Absolute historical source"]
        outside_id = historical_ids["Outside shared prefix"]
        unrelated_id = historical_ids["Unrelated source"]
        web_id = historical_ids["Web source takes precedence"]
        run_cli(
            database,
            "links",
            "add",
            str(ready_id),
            str(absolute_id),
            "--description",
            "Preserve this relationship during relocation.",
            "--json",
        )
        run_cli(
            database,
            "links",
            "add",
            str(single_id),
            str(absolute_id),
            "--description",
            "保留单文件来源的关联。",
            "--json",
        )
        original_ready = json.loads(run_cli(database, "show", str(ready_id), "--json"))
        original_absolute = json.loads(run_cli(database, "show", str(absolute_id), "--json"))
        assert original_absolute["created_at"] == CREATED_AT

        before = database_snapshot(database)
        assert before[2]["tags"] and before[2]["note_tags"] and before[2]["knowledge_links"]
        database_bytes = database.read_bytes()
        arguments = ("relocate-sources", "--old-root", str(old_root), "--new-root", str(new_root))
        preview_output = json.loads(run_cli(database, *arguments, "--json"))
        assert preview_output["confirmed"] is False and "result" not in preview_output
        assert "按 --old-root 下的相对路径解释" in preview_output["relative_source_note"]
        preview = {int(record["id"]): record for record in preview_output["preview"]}
        expected = {
            ready_id: ("relative_identifier", "ready", str(ready_target), True),
            missing_id: (
                "relative_identifier",
                "missing",
                str(new_root / "nested" / "missing.md"),
                False,
            ),
            single_id: ("relative_identifier", "ready", str(single_target), True),
            absolute_id: ("absolute", "ready", str(absolute_target), True),
            outside_id: ("absolute", "skipped", None, None),
            unrelated_id: ("absolute", "skipped", None, None),
            web_id: ("web", "skipped", None, None),
        }
        assert set(preview) == set(expected)
        for memory_id, values in expected.items():
            record = preview[memory_id]
            assert (
                tuple(
                    record[key]
                    for key in ("source_path_kind", "status", "target_file", "target_exists")
                )
                == values
            ), record
        assert preview[web_id]["source_url"] == WEB_SOURCE
        assert database.read_bytes() == database_bytes, "Preview changed the SQLite file bytes"
        assert database_snapshot(database) == before, "Preview changed SQLite rows or schema"
        print("PASS: preview is byte-for-byte read-only and reports ready/missing/skipped sources")

        confirmed = json.loads(run_cli(database, *arguments, "--confirm", "--json"))
        assert confirmed["confirmed"] is True
        result = {int(record["id"]): record for record in confirmed["result"]}
        assert set(result) == set(preview)
        for memory_id, record in result.items():
            expected_record = dict(preview[memory_id])
            if expected_record["status"] == "ready":
                expected_record.update(status="updated", reason="已更新")
            elif expected_record["status"] == "missing":
                expected_record["reason"] = "目标文件不存在，未更新"
            assert record == expected_record, record

        after = database_snapshot(database)
        assert after[:2] == before[:2], "Relocation changed the schema or note columns"
        assert set(after[2]) == set(before[2])
        for table_name, rows in before[2].items():
            if table_name != "notes":
                assert after[2][table_name] == rows, f"Relocation changed table {table_name}"
        columns = before[1]
        source_index = columns.index("source_file")
        id_index = columns.index("id")
        original_rows = {int(row[id_index]): row for row in before[2]["notes"]}
        updated_rows = {int(row[id_index]): row for row in after[2]["notes"]}
        assert set(updated_rows) == set(original_rows), "Relocation changed note IDs"
        expected_sources = {
            memory_id: row[source_index] for memory_id, row in original_rows.items()
        }
        expected_sources.update(
            {
                ready_id: str(ready_target),
                single_id: str(single_target),
                absolute_id: str(absolute_target),
            }
        )
        for memory_id, original_row in original_rows.items():
            updated_row = updated_rows[memory_id]
            assert updated_row[source_index] == expected_sources[memory_id]
            assert updated_row[:source_index] + updated_row[source_index + 1 :] == (
                original_row[:source_index] + original_row[source_index + 1 :]
            ), f"Relocation changed non-source fields for memory #{memory_id}"
        assert updated_rows[missing_id][source_index] == "nested/missing.md"
        print("通过：确认仅更新三个来源路径，并保留其余字段与关联数据")

        search = json.loads(run_cli(database, "search", SEARCH_TOKEN, "--json"))
        assert len(search) == 1 and int(search[0]["id"]) == ready_id
        assert search[0]["content"] == original_ready["content"]
        assert search[0]["source_file"] == str(ready_target)
        context = json.loads(run_cli(database, "source-context", str(ready_id), "--json"))
        assert context["source_field"] == "source_file"
        assert context["source_value"] == str(ready_target)
        assert {int(record["id"]) for record in context["records"]} == {ready_id}
        exported = {
            int(record["id"]): record
            for record in json.loads(run_cli(database, "export", "--format", "json"))
        }
        assert set(exported) == set(original_rows)
        for memory_id, source_file in expected_sources.items():
            assert exported[memory_id]["source_file"] == source_file
            assert exported[memory_id]["source"] == (
                WEB_SOURCE if memory_id == web_id else source_file
            )
        markdown_export = run_cli(database, "export", "--format", "markdown")
        assert markdown_export.startswith("# Memory Export\n")
        markdown_sections = markdown_export.split("\n## ")[1:]
        markdown_by_id = {}
        for section in markdown_sections:
            match = re.search(r"(?m)^- \*\*ID:\*\* (\d+)$", section)
            assert match is not None, section
            markdown_by_id[int(match.group(1))] = section
        assert set(markdown_by_id) == set(original_rows)
        for memory_id, source_file in expected_sources.items():
            assert (
                f"- **Source file:** {escape_markdown(str(source_file))}"
                in markdown_by_id[memory_id].splitlines()
            )
        assert (
            f"- **Source URL:** {escape_markdown(WEB_SOURCE)}"
            in markdown_by_id[web_id].splitlines()
        )
        assert database_snapshot(database) == after, "Search/context/export changed stored data"
        print("通过：搜索、来源上下文及 JSON/Markdown 导出均展示迁移后的来源")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
