"""通过真实 CLI 和网页 API 验证智能集合会动态查询记忆。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> str:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def request(base: str, path: str, *, method: str = "GET", body: object = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"} if data else {}
    value = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(value, timeout=5) as response:
        content = response.read()
        if "json" in response.headers.get("Content-Type", ""):
            return json.loads(content.decode("utf-8"))
        return content.decode("utf-8")


def reserve_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def start_server(database: Path, port: int, log_path: Path) -> subprocess.Popen[bytes]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    log = log_path.open("wb")
    server = subprocess.Popen(
        [
            sys.executable, "-m", "memory_hub", "--db", str(database), "serve",
            "--host", "127.0.0.1", "--port", str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    log.close()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(f"memory-hub serve 提前退出：\n{log_path.read_text(encoding='utf-8')}")
        try:
            request(base, "/")
            return server
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = error
            time.sleep(0.1)
    stop_server(server)
    raise RuntimeError(
        f"memory-hub serve 启动超时，最后错误：{last_error!r}\n"
        f"{log_path.read_text(encoding='utf-8')}"
    )


def stop_server(server: subprocess.Popen[bytes]) -> None:
    if server.poll() is None:
        server.terminate()
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=5)


def search_ids(base: str, filters: dict[str, object]) -> set[int]:
    parameters: list[tuple[str, str]] = []
    for key, value in filters.items():
        if value is None or value == "":
            continue
        if isinstance(value, list):
            parameters.extend((key, str(item)) for item in value)
        else:
            parameters.append((key, str(value)))
    result = request(base, "/api/search?" + urllib.parse.urlencode(parameters))
    return {int(memory["id"]) for memory in result["results"]}


def collection_list(base: str) -> list[dict[str, object]]:
    result = request(base, "/api/smart-collections")
    if isinstance(result, list):
        return result
    return result["collections"]


def main() -> None:
    with TemporaryDirectory(
        prefix=".memory-hub-smart-collections-", dir=ROOT
    ) as directory:
        root = Path(directory)
        database = root / "memories.sqlite3"
        original = json.loads(run_cli(
            database, "add", "Moss lantern care notes", "--tag", "garden", "--json",
        ))
        unrelated = json.loads(run_cli(
            database, "add", "Ocean current field notes", "--tag", "garden", "--json",
        ))
        matching = {"q": "moss lantern", "tag": ["garden"]}
        port = reserve_port()
        base = f"http://127.0.0.1:{port}"
        server = start_server(database, port, root / "server.log")
        try:
            page = request(base, "/")
            assert "智能集合" in page, "首页导航未显示智能集合入口"
            saved = request(base, "/api/smart-collections", method="POST", body={
                "name": "花园灯笼",
                "filters": matching,
            })
            collection_id = int(saved["id"])
            assert collection_list(base)
            collection_page = request(base, f"/collections/{collection_id}")
            assert "花园灯笼" in collection_page, "集合页面未显示集合名称"
            assert '<label>集合名称<input id="collection-rename-name"' in collection_page, (
                "集合页面未显示可编辑的集合名称"
            )
            assert search_ids(base, matching) == {int(original["id"])}

            added_match = json.loads(run_cli(
                database, "add", "Moss lantern seasonal schedule", "--tag", "garden", "--json",
            ))
            added_tag_mismatch = json.loads(run_cli(
                database, "add", "Moss lantern pruning guide", "--tag", "orchard", "--json",
            ))
            assert search_ids(base, matching) == {
                int(original["id"]), int(added_match["id"]),
            }, "新增匹配记忆应自动出现在集合筛选结果中，标签不匹配的记忆不应出现"
            assert int(unrelated["id"]) not in search_ids(base, matching)
        finally:
            stop_server(server)

        server = start_server(database, port, root / "server-restarted.log")
        try:
            saved_after_restart = next(
                collection for collection in collection_list(base)
                if int(collection["id"]) == collection_id
            )
            assert saved_after_restart["name"] == "花园灯笼"
            reopened_page = request(base, f"/collections/{collection_id}")
            assert "<h1>智能集合：花园灯笼</h1>" in reopened_page, (
                "重启后无法从集合入口打开已保存的集合"
            )
            assert search_ids(base, saved_after_restart["filters"]) == {
                int(original["id"]), int(added_match["id"]),
            }

            updated_filters = {"q": "moss lantern seasonal", "tag": ["garden"]}
            updated = request(
                base,
                f"/api/smart-collections/{collection_id}",
                method="PATCH",
                body={"name": "季节灯笼", "filters": updated_filters},
            )
            assert updated["name"] == "季节灯笼"
            assert search_ids(base, updated["filters"]) == {int(added_match["id"])}

            request(base, f"/api/smart-collections/{collection_id}", method="DELETE")
            assert all(int(item["id"]) != collection_id for item in collection_list(base))
            remaining = search_ids(base, {"q": "moss lantern", "tag": ["garden"]})
            assert {int(original["id"]), int(added_match["id"])} <= remaining
            assert int(added_tag_mismatch["id"]) not in remaining
        finally:
            stop_server(server)

    print("智能集合烟雾验证通过。")


if __name__ == "__main__":
    main()
