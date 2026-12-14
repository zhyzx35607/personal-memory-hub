"""Verify record correction through the CLI and a restarted web service."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "artifacts" / "memory-correction-smoke.md"
ORIGINAL = "Fictional moonstone observatory calibration location is ambervault."
CORRECTED = "Fictional moonstone observatory calibration location is cobaltvault."
OLD_QUERY = "ambervault"
NEW_QUERY = "cobaltvault"


def run_cli(database: Path, *arguments: str) -> object:
    environment = os.environ.copy()
    source_path = str(ROOT / "src")
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (source_path, environment.get("PYTHONPATH", "")) if value
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "--json",
            *arguments,
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"CLI command failed: {result.stderr}")
    return json.loads(result.stdout)


def reserve_port() -> int:
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return int(reservation.getsockname()[1])


def start_server(database: Path, port: int) -> subprocess.Popen[str]:
    environment = os.environ.copy()
    source_path = str(ROOT / "src")
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (source_path, environment.get("PYTHONPATH", "")) if value
    )
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "memory_hub",
            "--db",
            str(database),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def stop_server(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate(timeout=5)


def wait_for_server(process: subprocess.Popen[str], base: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = process.communicate()[1]
            raise AssertionError(f"Web service exited early: {output}")
        try:
            request_json(base, "/api/search")
            return
        except URLError:
            time.sleep(0.05)
    stop_server(process)
    raise AssertionError("Web service did not start within 15 seconds")


def request_json(
    base: str,
    path: str,
    *,
    method: str = "GET",
    body: dict[str, object] | None = None,
) -> tuple[int, object]:
    encoded = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(
        base + path,
        data=encoded,
        headers={"Content-Type": "application/json"} if encoded is not None else {},
        method=method,
    )
    with urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def search(base: str, query: str) -> tuple[str, list[dict[str, object]]]:
    path = "/api/search?" + urlencode({"q": query, "limit": "20"})
    status, response = request_json(base, path)
    assert status == 200
    assert isinstance(response, dict)
    results = response["results"]
    assert isinstance(results, list)
    return path, results


def run_smoke() -> tuple[int, int, int, int, list[dict[str, object]]]:
    calls: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="memory-correction-smoke-") as directory:
        database = Path(directory) / "memories.sqlite3"
        added = run_cli(database, "add", ORIGINAL)
        assert isinstance(added, dict)
        memory_id = int(added["id"])
        calls.append(
            {
                "label": "创建虚构原记录",
                "request": f'python -m memory_hub --db <临时数据库> --json add "{ORIGINAL}"',
                "response": {"id": memory_id, "content": added["content"]},
            }
        )

        port = reserve_port()
        base = f"http://127.0.0.1:{port}"
        process = start_server(database, port)
        initial_pid = process.pid
        try:
            wait_for_server(process, base)
            initial_path, initial_results = search(base, OLD_QUERY)
            assert len(initial_results) == 1, initial_results
            assert int(initial_results[0]["id"]) == memory_id, initial_results
            assert initial_results[0]["content"] == ORIGINAL, initial_results
            calls.append(
                {
                    "label": "首次搜索旧表述",
                    "request": f"GET {initial_path}",
                    "status": 200,
                    "response": [
                        {"id": int(initial_results[0]["id"]), "content": initial_results[0]["content"]}
                    ],
                }
            )

            correction_path = f"/api/records/{memory_id}"
            status, corrected_record = request_json(
                base,
                correction_path,
                method="POST",
                body={"content": CORRECTED},
            )
            assert status == 200
            assert isinstance(corrected_record, dict)
            assert int(corrected_record["id"]) == memory_id
            assert corrected_record["content"] == CORRECTED
            calls.append(
                {
                    "label": "更正原记录",
                    "request": f"POST {correction_path}",
                    "body": {"content": CORRECTED},
                    "status": status,
                    "response": {
                        "id": int(corrected_record["id"]),
                        "content": corrected_record["content"],
                    },
                }
            )

            old_path, old_results = search(base, OLD_QUERY)
            assert old_results == [], old_results
            calls.append(
                {
                    "label": "更正后搜索旧表述",
                    "request": f"GET {old_path}",
                    "status": 200,
                    "response": old_results,
                }
            )
            new_path, new_results = search(base, NEW_QUERY)
            assert len(new_results) == 1, new_results
            assert int(new_results[0]["id"]) == memory_id, new_results
            assert new_results[0]["content"] == CORRECTED, new_results
            calls.append(
                {
                    "label": "更正后搜索新表述",
                    "request": f"GET {new_path}",
                    "status": 200,
                    "response": [
                        {"id": int(new_results[0]["id"]), "content": new_results[0]["content"]}
                    ],
                }
            )

            stop_server(process)
            process = start_server(database, port)
            restarted_pid = process.pid
            assert restarted_pid != initial_pid
            wait_for_server(process, base)

            detail_path = f"/api/records/{memory_id}"
            detail_status, persisted_record = request_json(base, detail_path)
            assert detail_status == 200
            assert isinstance(persisted_record, dict)
            assert persisted_record["content"] == CORRECTED, persisted_record
            calls.append(
                {
                    "label": "服务重启后读取原记录",
                    "request": f"GET {detail_path}",
                    "status": detail_status,
                    "response": {
                        "id": int(persisted_record["id"]),
                        "content": persisted_record["content"],
                    },
                }
            )

            restarted_old_path, restarted_old_results = search(base, OLD_QUERY)
            assert restarted_old_results == [], restarted_old_results
            calls.append(
                {
                    "label": "服务重启后搜索旧表述",
                    "request": f"GET {restarted_old_path}",
                    "status": 200,
                    "response": restarted_old_results,
                }
            )
            restarted_new_path, restarted_new_results = search(base, NEW_QUERY)
            assert len(restarted_new_results) == 1, restarted_new_results
            assert int(restarted_new_results[0]["id"]) == memory_id, restarted_new_results
            assert restarted_new_results[0]["content"] == CORRECTED, restarted_new_results
            calls.append(
                {
                    "label": "服务重启后搜索新表述",
                    "request": f"GET {restarted_new_path}",
                    "status": 200,
                    "response": [
                        {
                            "id": int(restarted_new_results[0]["id"]),
                            "content": restarted_new_results[0]["content"],
                        }
                    ],
                }
            )
        finally:
            stop_server(process)
    return memory_id, port, initial_pid, restarted_pid, calls


def write_report(
    memory_id: int,
    port: int,
    initial_pid: int,
    restarted_pid: int,
    calls: list[dict[str, object]],
) -> None:
    lines = [
        "# 记忆更正真实服务冒烟记录",
        "",
        f"- 执行时间（UTC）：`{datetime.now(UTC).isoformat(timespec='seconds')}`。",
        "使用临时 SQLite 数据库和纯虚构资料；先经 CLI 创建记录，再通过真实 HTTP 服务搜索和更正。服务停止、重启后再次查询。临时数据库已在脚本结束时清理。",
        "",
        f"- 调用入口：`memory-hub serve --host 127.0.0.1 --port {port} --db <临时数据库>`。",
        f"- 服务进程：首次 PID `{initial_pid}`，重启后 PID `{restarted_pid}`（进程不同）。",
        f"- 记录编号：`{memory_id}`（从实际创建响应中提取，不依赖固定编号）。",
        "- 判定：更正入口响应正文为新内容；更正前旧词命中原文，更正后及重启后旧词均返回 `[]`，新词均命中同一编号及新正文。",
        "",
        "## 实际调用与响应",
        "",
    ]
    for index, call in enumerate(calls, start=1):
        lines.extend(
            [
                f"### {index}. {call['label']}",
                "",
                f"- 请求：`{call['request']}`",
            ]
        )
        if "body" in call:
            lines.append(f"- 请求正文：`{json.dumps(call['body'], ensure_ascii=False)}`")
        if "status" in call:
            lines.append(f"- HTTP 状态：`{call['status']}`")
        lines.extend(
            [
                "- 响应验证字段：",
                "  ```json",
                "  " + json.dumps(call["response"], ensure_ascii=False, indent=2).replace("\n", "\n  "),
                "  ```",
                "",
            ]
        )
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    memory_id, port, initial_pid, restarted_pid, calls = run_smoke()
    write_report(memory_id, port, initial_pid, restarted_pid, calls)
    print("记忆更正真实服务冒烟检查通过：创建、搜索、更正、重启与新旧词复查均通过。")
    print(f"可核验调用记录：{REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
