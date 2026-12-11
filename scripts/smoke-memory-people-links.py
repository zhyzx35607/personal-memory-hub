"""通过真实服务验证记忆详情的人物关联、聚合和搜索。"""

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
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if part
    )
    return env


def run_cli(database: Path, *arguments: str) -> dict[str, object]:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments, "--json"],
        cwd=ROOT,
        env=environment(),
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return json.loads(result.stdout)


def request_json(
    base: str,
    path: str,
    method: str = "GET",
    payload: dict[str, object] | None = None,
) -> object:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method=method,
    )
    try:
        with urlopen(request, timeout=10) as response:
            assert response.status in {200, 201}
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {path} 返回 HTTP {error.code}: {detail}") from error


def get_page(base: str, path: str) -> str:
    with urlopen(base + path, timeout=10) as response:
        assert response.status == 200
        return response.read().decode("utf-8")


def stop_app(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def start_app(database: Path) -> tuple[subprocess.Popen[bytes], str]:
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
        stderr=subprocess.STDOUT,
    )
    assert process.stdout is not None
    ready = select.select([process.stdout], [], [], 30)[0]
    startup_line = process.stdout.readline().decode("utf-8", errors="replace") if ready else ""
    match = re.search(r"http://127\.0\.0\.1:(\d+)", startup_line)
    if match is None:
        stop_app(process)
        raise RuntimeError(f"记忆服务启动失败：{startup_line.strip()}")

    base = f"http://127.0.0.1:{match.group(1)}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("记忆服务在启动检查前退出")
        try:
            request_json(base, "/api/search")
            return process, base
        except (URLError, TimeoutError, OSError):
            time.sleep(0.1)
    stop_app(process)
    raise RuntimeError("等待记忆服务启动超时")


def main() -> int:
    with TemporaryDirectory(prefix=".smoke-memory-people-links-", dir=ROOT) as temporary:
        database = Path(temporary) / "memories.sqlite3"
        server, base = start_app(database)
        try:
            first = run_cli(
                database,
                "add",
                "张三确认 release-checklist 中的客户偏好，并约定周五前答复。",
                "--title",
                "客户会面记录",
            )
            second = run_cli(
                database,
                "add",
                "与张三讨论 renewal-follow-up，计划下周继续合作并跟进报价。",
                "--title",
                "合作跟进记录",
            )
            first_id = int(first["id"])
            second_id = int(second["id"])

            detail_shell = get_page(base, f"/records/{first_id}")
            assert "相关人物" in detail_shell or "关联人物" in detail_shell
            assert "输入姓名或选择已有联系人" in detail_shell
            assert "personForm.addEventListener('submit'" in detail_shell
            assert "`/api/people/${person.id}/unlink`" in detail_shell

            created_person = request_json(
                base,
                "/api/people",
                "POST",
                {"name": "张三"},
            )
            person_id = int(created_person["id"])
            candidates = request_json(base, "/api/people?q=%E5%BC%A0%E4%B8%89")
            selected = next(person for person in candidates if int(person["id"]) == person_id)
            assert selected["name"] == "张三"

            request_json(base, f"/api/people/{person_id}/link", "POST", {"memory_id": first_id})
            request_json(base, f"/api/people/{person_id}/link", "POST", {"memory_id": second_id})

            for memory_id in (first_id, second_id):
                record = request_json(base, f"/api/records/{memory_id}")
                assert record["people"] == ["张三"]

            person_page = get_page(base, f"/people/{person_id}")
            assert "按时间回顾关联记忆" in person_page
            person = request_json(base, f"/api/people/{person_id}")
            named_person_page = get_page(base, "/people?name=%E5%BC%A0%E4%B8%89")
            assert (
                "const queryName = new URLSearchParams(location.search).get('name');"
                in named_person_page
            )
            assert (
                "request('/api/people?name=' + encodeURIComponent(queryName))"
                in named_person_page
            )
            person_by_name = request_json(base, "/api/people?name=%E5%BC%A0%E4%B8%89")
            assert int(person_by_name["id"]) == person_id
            linked = person["linked_memories"]
            assert [int(memory["id"]) for memory in linked] == [first_id, second_id]
            assert [memory["source_ref"]["href"] for memory in linked] == [
                f"/records/{first_id}",
                f"/records/{second_id}",
            ]
            graph = request_json(base, f"/api/memory-map/memory/{first_id}")
            person_nodes = [node for node in graph["nodes"] if node["type"] == "person"]
            assert person_nodes[0]["href"] == "/people?name=%E5%BC%A0%E4%B8%89"
            for memory in linked:
                record_page = get_page(base, memory["source_ref"]["href"])
                assert "相关人物" in record_page or "关联人物" in record_page

            for query, memory_id in (("release-checklist", first_id), ("renewal-follow-up", second_id)):
                result = request_json(base, f"/api/search?q={query}")
                found = next(item for item in result["results"] if int(item["id"]) == memory_id)
                assert "张三" in found["people"]

            search_shell = get_page(base, "/")
            assert "page.href = '/people?' + new URLSearchParams({ name: person });" in search_shell
            assert "page.textContent = `人物：${person}`;" in search_shell

            removed = request_json(
                base,
                f"/api/people/{person_id}/unlink",
                "POST",
                {"memory_id": first_id},
            )
            assert removed["unlinked"] is True
            unlinked_record = request_json(base, f"/api/records/{first_id}")
            assert "张三" not in unlinked_record["people"]
            first_search = request_json(base, "/api/search?q=release-checklist")
            first_result = next(
                item for item in first_search["results"] if int(item["id"]) == first_id
            )
            assert "张三" not in first_result["people"]
            remaining = request_json(base, f"/api/people/{person_id}")
            assert [int(memory["id"]) for memory in remaining["linked_memories"]] == [second_id]
        finally:
            stop_app(server)

    print("真实服务已关联两条记忆、聚合人物记录、显示搜索人物标签并解除关联。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
