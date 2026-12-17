"""Smoke-check multilevel knowledge-graph traversal through CLI and HTTP API."""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
STARTUP_TIMEOUT_SECONDS = 30


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if part
    )
    env["PYTHONUTF8"] = "1"
    return env


def run_cli(database: Path, *arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment(),
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI command failed ({' '.join(arguments)}):\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def start_server(database: Path) -> tuple[subprocess.Popen[bytes], str]:
    process = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            "0",
        ],
        cwd=ROOT,
        env=environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    ready = select.select([process.stdout], [], [], STARTUP_TIMEOUT_SECONDS)[0]
    startup_line = process.stdout.readline().decode("utf-8", errors="replace") if ready else ""
    match = re.search(r"http://127\.0\.0\.1:(\d+)", startup_line)
    if match is None:
        stop_server(process)
        error = process.stderr.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"memory-hub 服务启动失败：{startup_line.strip()} {error.strip()}"
        )

    base = f"http://127.0.0.1:{match.group(1)}"
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            error = process.stderr.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"memory-hub 服务提前退出：{error.strip()}")
        try:
            with urlopen(f"{base}/api/search", timeout=5) as response:
                if response.status == 200:
                    return process, base
        except (URLError, TimeoutError, OSError):
            time.sleep(0.1)

    stop_server(process)
    error = process.stderr.read().decode("utf-8", errors="replace")
    raise RuntimeError(f"memory-hub 服务未能就绪：{error.strip()}")


def stop_server(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _identifier(value: object) -> int:
    if isinstance(value, dict):
        value = value.get("id")
    return int(value)


def graph_records(payload: object) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []

    def visit(value: object) -> None:
        if isinstance(value, dict):
            if {"id", "title", "depth", "path"}.issubset(value):
                records.append(value)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(payload)
    return records


def check_graph(
    payload: object,
    start_id: int,
    expected: dict[int, tuple[str, int, list[int]]],
) -> None:
    records = graph_records(payload)
    assert records, f"graph response has no id/title/depth/path records: {payload!r}"
    by_id = {_identifier(record["id"]): record for record in records}
    assert len(by_id) == len(records), f"duplicate graph records: {records!r}"
    assert set(by_id) == set(expected), f"unexpected graph nodes: {records!r}"

    for memory_id, (title, depth, path) in expected.items():
        record = by_id[memory_id]
        assert record["title"] == title, record
        assert int(record["depth"]) == depth, record
        actual_path = [_identifier(item) for item in record["path"]]
        assert actual_path == path, record
        assert actual_path[0] == start_id and actual_path[-1] == memory_id, record


def run_smoke() -> None:
    titles = (
        "图谱起点",
        "第一层关联",
        "第二层关联",
        "深层关联",
        "孤立记忆",
    )
    contents = (
        "记忆图谱冒烟验证起点。",
        "记忆图谱冒烟验证第一层。",
        "记忆图谱冒烟验证第二层。",
        "记忆图谱冒烟验证第三层。",
        "记忆图谱冒烟验证无关联起点。",
    )

    with TemporaryDirectory(prefix="memory-hub-graph-") as directory:
        temporary_path = Path(directory)
        database = temporary_path / "memories.sqlite3"
        memory_ids = []
        for title, content in zip(titles, contents):
            record = json.loads(
                run_cli(database, "add", content, "--title", title, "--json")
            )
            memory_ids.append(int(record["id"]))

        root_id, first_id, second_id, third_id, isolated_id = memory_ids
        for source_id, target_id, description in (
            (root_id, first_id, "起点连接第一层"),
            (first_id, second_id, "第一层连接第二层"),
            (second_id, third_id, "第二层连接第三层"),
        ):
            run_cli(
                database,
                "links",
                "add",
                str(source_id),
                str(target_id),
                "--description",
                description,
                "--json",
            )

        browse_arguments = ("links", "browse", str(root_id), "--depth", "2", "--json")
        cli_graph = json.loads(run_cli(database, *browse_arguments))
        expected = {
            first_id: (titles[1], 1, [root_id, first_id]),
            second_id: (titles[2], 2, [root_id, first_id, second_id]),
        }
        check_graph(cli_graph, root_id, expected)
        cli_isolated_graph = json.loads(
            run_cli(
                database,
                "links",
                "browse",
                str(isolated_id),
                "--depth",
                "2",
                "--json",
            )
        )
        assert cli_isolated_graph == [], cli_isolated_graph

        server, base = start_server(database)
        try:
            query = urlencode({"depth": 2})
            with urlopen(
                f"{base}/api/records/{root_id}/knowledge-graph?{query}", timeout=5
            ) as response:
                assert response.status == 200
                api_graph = json.load(response)
            check_graph(api_graph, root_id, expected)

            with urlopen(
                f"{base}/api/records/{isolated_id}/knowledge-graph?{query}", timeout=5
            ) as response:
                assert response.status == 200
                isolated_graph = json.load(response)
            assert graph_records(isolated_graph) == [], isolated_graph
        finally:
            stop_server(server)

    assert not temporary_path.exists(), "temporary database directory was not removed"


if __name__ == "__main__":
    run_smoke()
    print("多层记忆图谱冒烟验证通过：CLI 与 HTTP API 遍历及空结果均正常。")
