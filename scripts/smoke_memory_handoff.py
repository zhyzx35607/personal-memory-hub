#!/usr/bin/env python3
"""Exercise the real HTTP and MCP Markdown handoff flows using a temporary DB."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
TITLE = "虚构交接演练"
SELECTED_TITLES = ("虚构无来源记录", "虚构来源记录")
FIXTURES = (
    {
        "content": "虚构记录甲：保留迁移检查清单。",
        "title": "虚构来源记录",
        "source_url": "https://example.invalid/fictional-handoff-source",
        "note": "虚构备注甲：复核链接来源。",
    },
    {
        "content": "虚构记录乙：先确认离线副本完整。",
        "title": "虚构无来源记录",
        "source_url": None,
        "note": "虚构备注乙：检查副本完整性。",
    },
    {
        "content": "虚构排除记录：不得进入交接文档。",
        "title": "虚构未选记录",
        "source_url": None,
        "note": None,
    },
)


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _json_line(
    path: Path,
    value: object,
    *,
    temporary_paths: tuple[Path, ...] = (),
) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                _sanitize(value, temporary_paths),
                ensure_ascii=False,
                sort_keys=True,
            )
            + "\n"
        )


def _sanitize(value: object, temporary_paths: tuple[Path, ...] = ()) -> object:
    if isinstance(value, str):
        for temporary_path in sorted(
            temporary_paths,
            key=lambda item: len(str(item)),
            reverse=True,
        ):
            value = value.replace(str(temporary_path), "<TEMP_PATH>")
        return value
    if isinstance(value, dict):
        return {
            str(item_key): _sanitize(item_value, temporary_paths)
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        return [_sanitize(item, temporary_paths) for item in value]
    return value


def _record_command(
    path: Path,
    command: list[str],
    returncode: int,
    *,
    expected_termination: bool = False,
    temporary_paths: tuple[Path, ...] = (),
) -> None:
    rendered = ["<PYTHON>" if index == 0 else part for index, part in enumerate(command)]
    rendered = _sanitize(rendered, temporary_paths)
    _json_line(
        path,
        {
            "command": rendered,
            "exit_code": returncode,
            "expected_termination": expected_termination,
        },
        temporary_paths=temporary_paths,
    )


def _request_http(
    evidence_path: Path,
    base_url: str,
    name: str,
    route: str,
    *,
    method: str = "POST",
    payload: object | None = None,
    expected_status: int = 200,
    temporary_paths: tuple[Path, ...] = (),
) -> tuple[int, object]:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(base_url + route, data=encoded, method=method)
    if encoded is not None:
        request.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        with urlopen(request, timeout=5) as response:
            status = response.status
            body = response.read()
            content_type = response.headers.get("Content-Type", "")
    except HTTPError as error:
        status = error.code
        body = error.read()
        content_type = error.headers.get("Content-Type", "")

    decoded = body.decode("utf-8")
    if "json" in content_type:
        response_body: object = json.loads(decoded)
    else:
        response_body = decoded
    _json_line(
        evidence_path / "http_requests_responses.jsonl",
        {
            "entrypoint": "http",
            "operation": name,
            "request": {"method": method, "path": route, "body": payload},
            "response": {"status": status, "body": response_body},
        },
        temporary_paths=temporary_paths,
    )
    if status != expected_status:
        raise RuntimeError(f"HTTP {name} returned {status}, expected {expected_status}")
    return status, response_body


def _wait_for_server(process: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"HTTP server exited early with status {process.returncode}")
        try:
            with urlopen(base_url + "/", timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.1)
    raise RuntimeError("Timed out waiting for the HTTP server")


def _tool_text(result: object) -> str:
    if getattr(result, "isError", False):
        raise RuntimeError("MCP handoff tool returned an error")
    content = getattr(result, "content", [])
    if not content or getattr(content[0], "type", None) != "text":
        raise AssertionError("MCP handoff tool returned no text content")
    return str(content[0].text)


def _assert_handoff(
    markdown: str,
    selected_ids: list[int],
    selected_records: list[dict[str, object]],
    notes: dict[str, str],
    excluded: dict[str, object],
) -> None:
    if not markdown.startswith(f"# {TITLE}\n"):
        raise AssertionError("Handoff Markdown has an unexpected title")
    heading_offsets = [markdown.index(f"## {record['title']}") for record in selected_records]
    if heading_offsets != sorted(heading_offsets):
        raise AssertionError("Handoff Markdown did not preserve the selected ID order")
    rendered_ids = [
        int(markdown[offset:].split("记忆编号：#", 1)[1].splitlines()[0])
        for offset in [markdown.index(f"## {record['title']}") for record in selected_records]
    ]
    if rendered_ids != selected_ids:
        raise AssertionError("Handoff Markdown IDs differ from the explicit selection order")

    for record in selected_records:
        memory_id = int(record["id"])
        expected_values = (
            str(record["content"]),
            f"记忆编号：#{memory_id}",
            f"记录时间：{record['created_at']}",
            f"### 本次导出备注\n\n{notes[str(memory_id)]}",
        )
        missing = [value for value in expected_values if value not in markdown]
        if missing:
            raise AssertionError(f"Handoff Markdown is missing selected record data: {missing!r}")
        source_url = record.get("source_url")
        if source_url:
            if f"原始链接：{source_url}" not in markdown:
                raise AssertionError("Handoff Markdown omitted a selected source URL")
        elif "来源：未记录" not in markdown:
            raise AssertionError("Handoff Markdown omitted the missing-source marker")

    for excluded_value in (excluded["title"], excluded["content"]):
        if str(excluded_value) in markdown:
            raise AssertionError("Handoff Markdown contains an unselected record")


def _selection_from_search(
    results: object,
    all_records: list[dict[str, object]],
) -> tuple[list[int], list[dict[str, object]], dict[str, str]]:
    if not isinstance(results, list):
        raise AssertionError("Search did not return a result list")
    records_by_id = {int(record["id"]): record for record in all_records}
    results_by_title = {
        str(result["title"]): int(result["id"])
        for result in results
        if isinstance(result, dict) and result.get("id") is not None
    }
    expected_ids = set(records_by_id)
    if set(results_by_title.values()) != expected_ids:
        raise AssertionError("Search results did not return all three fictional records")
    try:
        selected_ids = [results_by_title[title] for title in SELECTED_TITLES]
    except KeyError as error:
        raise AssertionError("Search results omitted a record intended for selection") from error
    selected_records = [records_by_id[memory_id] for memory_id in selected_ids]
    notes_by_title = {str(fixture["title"]): fixture["note"] for fixture in FIXTURES}
    notes = {
        str(memory_id): str(notes_by_title[str(record["title"])])
        for memory_id, record in zip(selected_ids, selected_records, strict=True)
    }
    return selected_ids, selected_records, notes


def _make_mcp_launcher(path: Path) -> None:
    path.write_text(
        """from __future__ import annotations
import json
import os
import subprocess
import sys
import threading

log_path, db_path = sys.argv[1], sys.argv[2]
command = [sys.executable, '-m', 'memory_hub', '--db', db_path, 'mcp']
child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, bufsize=0)

def record_command(command, exit_code):
    rendered = ['<PYTHON>' if index == 0 else part for index, part in enumerate(command)]
    redactions = [
        (db_path, '<TEMP_DB>'),
        (log_path, '<EVIDENCE_DIRECTORY>/commands.jsonl'),
        (os.path.dirname(os.path.abspath(__file__)), '<TEMP_PATH>'),
        (os.path.dirname(os.path.abspath(log_path)), '<TEMP_PATH>'),
    ]
    for index, part in enumerate(rendered):
        if part == '<PYTHON>':
            continue
        for path, replacement in sorted(redactions, key=lambda item: len(item[0]), reverse=True):
            part = part.replace(path, replacement)
        rendered[index] = part
    with open(log_path, 'a', encoding='utf-8') as stream:
        stream.write(json.dumps({'command': rendered, 'exit_code': exit_code,
                                 'expected_termination': False}) + '\\n')

def forward(source, destination, close_destination=False):
    try:
        while True:
            chunk = source.read(4096)
            if not chunk:
                break
            destination.write(chunk)
            destination.flush()
    except (BrokenPipeError, OSError):
        pass
    finally:
        if close_destination:
            try:
                destination.close()
            except OSError:
                pass

to_child = threading.Thread(target=forward, args=(sys.stdin.buffer, child.stdin, True), daemon=True)
to_parent = threading.Thread(target=forward, args=(child.stdout, sys.stdout.buffer), daemon=True)
to_child.start()
to_parent.start()
try:
    status = child.wait()
finally:
    if child.poll() is None:
        child.terminate()
        child.wait()
    to_parent.join(timeout=2)
    try:
        child.stdout.close()
    except OSError:
        pass
    record_command(command, child.returncode)
    record_command([sys.executable, *sys.argv], child.returncode)
sys.exit(child.returncode)
""",
        encoding="utf-8",
    )


def _verify_in_fresh_process(
    database: Path,
    snapshots: list[dict[str, object]],
    environment: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    verifier = """import json, sys
from memory_hub.store import MemoryStore
store = MemoryStore(sys.argv[1])
try:
    expected = json.load(sys.stdin)
    actual = [store.get(int(row['id'])) for row in expected]
    ok = actual == expected and all(row is not None for row in actual)
    print(json.dumps({'ok': ok, 'count': len(actual)}))
    raise SystemExit(0 if ok else 1)
finally:
    store.close()
"""
    command = [sys.executable, "-c", verifier, str(database)]
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        input=json.dumps(snapshots, ensure_ascii=False),
        text=True,
        capture_output=True,
        check=False,
    )
    return result, command


async def _exercise_mcp(
    params: StdioServerParameters,
    evidence_path: Path,
    all_records: list[dict[str, object]],
    temporary_paths: tuple[Path, ...],
) -> tuple[str, str, list[int], list[dict[str, object]]]:
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            search_query = "虚构"
            search_result = await session.call_tool("search", {"query": search_query, "limit": 20})
            search_text = _tool_text(search_result)
            try:
                search_results = json.loads(search_text)
            except json.JSONDecodeError as error:
                raise AssertionError("MCP search did not return JSON") from error
            _json_line(
                evidence_path / "mcp_requests_responses.jsonl",
                {
                    "entrypoint": "mcp_stdio",
                    "operation": "search",
                    "request": {"query": search_query, "limit": 20},
                    "response": search_results,
                },
                temporary_paths=temporary_paths,
            )
            selected_ids, selected_records, notes = _selection_from_search(
                search_results, all_records
            )
            arguments = {"ids": selected_ids, "title": TITLE, "notes": notes}
            preview_result = await session.call_tool("handoff_preview", arguments)
            preview_text = _tool_text(preview_result)
            try:
                preview = json.loads(preview_text)
            except json.JSONDecodeError as error:
                raise AssertionError("MCP preview did not return JSON") from error
            if preview.get("ids") != selected_ids or not isinstance(preview.get("markdown"), str):
                raise AssertionError("MCP preview did not return the selected IDs and Markdown")
            _json_line(
                evidence_path / "mcp_requests_responses.jsonl",
                {
                    "entrypoint": "mcp_stdio",
                    "operation": "handoff_preview",
                    "request": arguments,
                    "response": preview,
                },
                temporary_paths=temporary_paths,
            )

            export_result = await session.call_tool("handoff_export", arguments)
            export_markdown = _tool_text(export_result)
            _json_line(
                evidence_path / "mcp_requests_responses.jsonl",
                {
                    "entrypoint": "mcp_stdio",
                    "operation": "handoff_export",
                    "request": arguments,
                    "response": export_markdown,
                },
                temporary_paths=temporary_paths,
            )
    return str(preview["markdown"]), export_markdown, selected_ids, selected_records


def _run_smoke(
    evidence_path: Path,
    command_log: Path,
    checks: dict[str, object],
    temporary_paths: list[Path],
) -> None:
    with tempfile.TemporaryDirectory(prefix="memory-handoff-smoke-") as temporary:
        runtime_path = Path(temporary)
        temporary_paths.append(runtime_path)
        path_redactions = tuple(temporary_paths)
        database = runtime_path / "memory-handoff.sqlite3"
        environment = os.environ.copy()
        existing_pythonpath = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (str(ROOT / "src"), existing_pythonpath) if part
        )
        environment["PYTHONUTF8"] = "1"
        environment["MEMORY_HUB_DB"] = str(database)

        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        http_command = [
            sys.executable,
            "-m",
            "memory_hub",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--db",
            str(database),
        ]
        server = subprocess.Popen(
            http_command,
            cwd=ROOT,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        server_code: int | None = None
        try:
            _wait_for_server(server, base_url)
            inbox_ids: list[int] = []
            selected_records: list[dict[str, object]] = []
            all_records: list[dict[str, object]] = []
            for fixture in FIXTURES:
                capture_payload: dict[str, object] = {"content": fixture["content"]}
                if fixture["source_url"]:
                    capture_payload["source_url"] = fixture["source_url"]
                _, capture = _request_http(
                    evidence_path,
                    base_url,
                    "capture_inbox_item",
                    "/api/inbox",
                    payload=capture_payload,
                    expected_status=201,
                    temporary_paths=path_redactions,
                )
                if not isinstance(capture, dict) or capture.get("status") != "open":
                    raise AssertionError("HTTP capture did not create an open inbox item")
                inbox_id = int(capture["id"])
                inbox_ids.append(inbox_id)

                _, promoted = _request_http(
                    evidence_path,
                    base_url,
                    "promote_inbox_item",
                    f"/api/inbox/{inbox_id}/promote",
                    payload={"title": fixture["title"]},
                    temporary_paths=path_redactions,
                )
                if not isinstance(promoted, dict):
                    raise AssertionError("HTTP promotion did not return a memory record")
                if promoted.get("content") != fixture["content"]:
                    raise AssertionError("Promoted content differs from the original capture")
                if promoted.get("source_url") != fixture["source_url"]:
                    raise AssertionError("Promoted source information differs from the capture")
                all_records.append(promoted)

            search_query = "虚构"
            search_route = "/api/search?" + urlencode({"q": search_query, "limit": 20})
            _, search_response = _request_http(
                evidence_path,
                base_url,
                "search_memories_for_handoff",
                search_route,
                method="GET",
                temporary_paths=path_redactions,
            )
            if not isinstance(search_response, dict):
                raise AssertionError("HTTP search did not return JSON")
            selected_ids, selected_records, notes = _selection_from_search(
                search_response.get("results"), all_records
            )
            payload = {"ids": selected_ids, "title": TITLE, "notes": notes}
            _, preview_response = _request_http(
                evidence_path,
                base_url,
                "handoff_preview",
                "/api/markdown-bundle/preview",
                payload=payload,
                temporary_paths=path_redactions,
            )
            if not isinstance(preview_response, dict):
                raise AssertionError("HTTP preview did not return JSON")
            if preview_response.get("ids") != selected_ids:
                raise AssertionError("HTTP preview did not preserve explicit ID selection order")
            http_preview = str(preview_response["markdown"])
            _, http_export = _request_http(
                evidence_path,
                base_url,
                "handoff_export",
                "/api/markdown-bundle",
                payload=payload,
                temporary_paths=path_redactions,
            )
            if not isinstance(http_export, str):
                raise AssertionError("HTTP export did not return Markdown")

            excluded = all_records[2]
            _assert_handoff(http_preview, selected_ids, selected_records, notes, excluded)
            if http_export != http_preview:
                raise AssertionError("HTTP preview and export Markdown differ")
            (evidence_path / "http_preview.md").write_text(
                http_preview, encoding="utf-8"
            )
            (evidence_path / "http_export.md").write_text(
                http_export, encoding="utf-8"
            )
            checks["checks"] = {
                "http_search_then_explicit_id_selection": True,
                "http_selection_order": True,
                "http_selected_content_and_notes": True,
                "http_timestamps_and_source_handling": True,
                "http_excluded_unselected_record": True,
                "http_preview_matches_export": True,
            }

            launcher = runtime_path / "mcp_stdio_launcher.py"
            _make_mcp_launcher(launcher)
            mcp_params = StdioServerParameters(
                command=sys.executable,
                args=[str(launcher), str(command_log), str(database)],
                env=environment,
            )
            mcp_preview, mcp_export, mcp_selected_ids, mcp_selected_records = asyncio.run(
                _exercise_mcp(mcp_params, evidence_path, all_records, path_redactions)
            )
            if mcp_selected_ids != selected_ids:
                raise AssertionError("HTTP and MCP search selected different memory IDs")
            _assert_handoff(mcp_preview, mcp_selected_ids, mcp_selected_records, notes, excluded)
            if mcp_export != mcp_preview:
                raise AssertionError("MCP preview and export Markdown differ")
            if mcp_preview != http_preview:
                raise AssertionError("HTTP and MCP handoff Markdown differ")
            (evidence_path / "mcp_preview.md").write_text(
                mcp_preview, encoding="utf-8"
            )
            (evidence_path / "mcp_export.md").write_text(
                mcp_export, encoding="utf-8"
            )
            checks["checks"].update(
                {
                    "mcp_selection_order": True,
                    "mcp_search_then_explicit_id_selection": True,
                    "mcp_selected_content_and_notes": True,
                    "mcp_timestamps_and_source_handling": True,
                    "mcp_excluded_unselected_record": True,
                    "mcp_preview_matches_export": True,
                    "http_and_mcp_match": True,
                }
            )

            verifier, verifier_command = _verify_in_fresh_process(
                database, all_records, environment
            )
            _record_command(
                command_log,
                verifier_command,
                verifier.returncode,
                temporary_paths=path_redactions,
            )
            if verifier.returncode != 0:
                raise AssertionError(
                    "Fresh-process database integrity check failed: "
                    + verifier.stderr.strip()
                )
            integrity = json.loads(verifier.stdout)
            if integrity != {"ok": True, "count": 3}:
                raise AssertionError("Fresh process did not verify all three unchanged records")
            checks["checks"]["fresh_process_source_records_unchanged"] = True
            checks["record_count"] = len(all_records)
            checks["selected_ids_in_order"] = selected_ids
            checks["unselected_id"] = int(excluded["id"])
            checks["timestamps_verified"] = [record["created_at"] for record in selected_records]
            checks["inbox_ids"] = inbox_ids
            checks["result"] = "passed"
        finally:
            server.terminate()
            try:
                server_code = server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server_code = server.wait(timeout=5)
            _record_command(
                command_log,
                http_command,
                int(server_code),
                expected_termination=(server_code in (-15, 143)),
                temporary_paths=path_redactions,
            )


def main() -> int:
    evidence_path = Path(
        tempfile.mkdtemp(prefix="memory-handoff-smoke-evidence-", dir=tempfile.gettempdir())
    )
    command_log = evidence_path / "commands.jsonl"
    checks: dict[str, object] = {
        "evidence_directory": "<EVIDENCE_DIRECTORY>",
        "fictional_data": True,
        "checks": {},
    }
    temporary_paths = [evidence_path]
    exit_code = 0
    pending_exception: BaseException | None = None

    try:
        _run_smoke(evidence_path, command_log, checks, temporary_paths)
    except BaseException as error:
        pending_exception = error
        if isinstance(error, KeyboardInterrupt):
            exit_code = 130
        elif isinstance(error, SystemExit):
            if isinstance(error.code, int):
                exit_code = error.code
            else:
                exit_code = 1 if error.code is not None else 0
        else:
            exit_code = 1
        checks["result"] = "failed"
        checks["error"] = {
            "type": type(error).__name__,
            "message": str(error),
        }
        if isinstance(error, Exception):
            traceback.print_exc()
    finally:
        path_redactions = tuple(temporary_paths)
        _record_command(
            command_log,
            [sys.executable, *sys.argv],
            exit_code,
            temporary_paths=path_redactions,
        )
        (evidence_path / "summary.json").write_text(
            json.dumps(
                _sanitize(checks, path_redactions),
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

    if pending_exception is not None and not isinstance(pending_exception, Exception):
        raise pending_exception
    if exit_code == 0:
        print(f"Memory handoff smoke passed. Evidence: {evidence_path}")
    else:
        print(f"Memory handoff smoke failed. Evidence: {evidence_path}", file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
