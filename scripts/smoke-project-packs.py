#!/usr/bin/env python3
"""Exercise project packs through the real search and web API entry points."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPORT = ROOT / "artifacts" / "project-packs-smoke.md"
PROJECT = "城市步道地图"


def request(base: str, path: str, *, method: str = "GET", body: object = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"} if data else {}
    request_value = urllib.request.Request(
        base + path, data=data, headers=headers, method=method
    )
    with urllib.request.urlopen(request_value, timeout=5) as response:
        content = response.read()
        content_type = response.headers.get("Content-Type", "")
        if "json" in content_type:
            return json.loads(content.decode("utf-8")), content_type
        return content, content_type


def start_server(database: Path, port: int) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [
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
        ],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def wait_for_server(process: subprocess.Popen[str], base: str) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = process.communicate()[0]
            raise RuntimeError(f"memory-hub serve exited early:\n{output}")
        try:
            request(base, "/")
            return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.1)
    process.terminate()
    output = process.communicate(timeout=5)[0]
    raise RuntimeError(f"memory-hub serve did not start:\n{output}")


def stop_server(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate(timeout=5)


def reserve_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])


def add_sample_memories(database: Path) -> list[dict[str, object]]:
    from memory_hub.store import MemoryStore

    samples = [
        (
            "城市步道地图｜项目背景",
            "我们正在整理一份适合周末徒步者使用的城市步道地图。首批内容聚焦河岸步道，帮助第一次到访的人找到入口、饮水点和公共交通站点。",
            "https://example.org/city-walks/background",
            "2026-10-02T09:00:00+00:00",
        ),
        (
            "城市步道地图｜首版范围决定",
            "讨论后决定首版只收录河岸区域的三条步道；每条步道至少标出起点、终点、饮水点和最近的公交站。",
            "https://example.org/city-walks/scope-decision",
            "2026-10-05T09:00:00+00:00",
        ),
        (
            "城市步道地图｜发布前待办",
            "确认三条步道的季节性封闭日期，并复核公共交通站点名称。两项核对完成后，再安排志愿者走访其中一条路线。",
            "https://example.org/city-walks/release-checklist",
            "2026-10-08T09:00:00+00:00",
        ),
    ]
    store = MemoryStore(database)
    try:
        return [
            store.add(
                content,
                title=title,
                tags=[PROJECT, "项目资料包示例"],
                project=PROJECT,
                source_url=source,
                created_at=created_at,
            )
            for title, content, source, created_at in samples
        ]
    finally:
        store.close()


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run_smoke() -> list[str]:
    steps: list[str] = []
    with tempfile.TemporaryDirectory(prefix="project-packs-smoke-") as directory:
        database = Path(directory) / "memory.sqlite3"
        original = add_sample_memories(database)
        expected_ids = [int(memory["id"]) for memory in original]
        port = reserve_port()
        base = f"http://127.0.0.1:{port}"

        process = start_server(database, port)
        try:
            wait_for_server(process, base)
            page, page_type = request(base, "/project-packs")
            check("text/html" in page_type and "项目资料包" in page.decode("utf-8"), "资料包页面不可用")
            steps.append("打开 /project-packs 页面：通过")

            query = urllib.parse.urlencode({"q": PROJECT, "limit": "20"})
            search, _ = request(base, f"/api/search?{query}")
            found = [item for item in search["results"] if int(item["id"]) in expected_ids]
            check({int(item["id"]) for item in found} == set(expected_ids), "搜索未找到全部三条示例记忆")
            steps.append("通过网页搜索 API 搜索示例项目：找到三条记忆")

            created, _ = request(
                base,
                "/api/project-packs",
                method="POST",
                body={"name": f"{PROJECT}交接", "description": "供下一位维护者快速接手。"},
            )
            pack_id = int(created["id"])
            reference_ids: list[int] = []
            for memory_id in expected_ids:
                reference, _ = request(
                    base,
                    f"/api/project-packs/{pack_id}/memories",
                    method="POST",
                    body={"memory_id": memory_id, "note": f"交接备注：记忆 {memory_id}。"},
                )
                reference_ids.append(int(reference["id"]))
            request(
                base,
                f"/api/project-packs/{pack_id}/order",
                method="POST",
                body={"reference_ids": list(reversed(reference_ids))},
            )
            request(
                base,
                f"/api/project-packs/{pack_id}",
                method="PATCH",
                body={
                    "description": "交接时先读背景，再看决定和发布清单。",
                    "background": "地图先服务第一次到访河岸步道的周末徒步者。",
                    "decisions": "首版只覆盖三条河岸步道，并标注交通与饮水信息。",
                    "next_steps": "本周复核封闭日期和站点名称，再安排实地走访。",
                },
            )
            steps.append("加入三条搜索结果、调整顺序并保存项目章节：通过")
            stop_server(process)
            process = start_server(database, port)
            wait_for_server(process, base)

            saved, _ = request(base, f"/api/project-packs/{pack_id}")
            check(saved["background"].startswith("地图先服务"), "重启后背景未保存")
            check([item["memory_id"] for item in saved["items"]] == list(reversed(expected_ids)), "重启后资料顺序有误")
            steps.append("停止并重启真实服务后重开资料包：章节和顺序仍在")

            archive_bytes, content_type = request(
                base, f"/api/project-packs/{pack_id}/download.zip"
            )
            check("zip" in content_type or "octet-stream" in content_type, "下载入口未返回 ZIP")
            archive_path = Path(directory) / "handover.zip"
            archive_path.write_bytes(archive_bytes)
            with zipfile.ZipFile(archive_path) as archive:
                names = archive.namelist()
                overview = archive.read("项目资料总览.md").decode("utf-8")
                check(names[0] == "项目资料总览.md", "ZIP 总览文件缺失或顺序错误")
                check(len(names) == 4, "ZIP 应包含总览和三条引用记忆")
                for title in ("背景", "已做决定", "待处理事项"):
                    check(f"## {title}" in overview, f"总览缺少章节：{title}")
                check("地图先服务第一次到访" in overview, "总览缺少已保存的中文背景")
                check("发布清单" in overview, "总览缺少已保存的待办")
                for index, reference in enumerate(saved["items"], start=1):
                    reference_name = names[index]
                    expected_name = f"引用记忆/{index:02d}-{reference['title']}.md"
                    check(reference_name == expected_name, "ZIP 引用文件顺序或标题有误")
                    memory_text = archive.read(reference_name).decode("utf-8")
                    check(reference["title"] in memory_text, "引用文件缺少原始标题")
                    check(reference["memory_date"] in memory_text, "引用文件缺少原始日期")
                    check(reference["source"] in memory_text, "引用文件缺少来源信息")
                    check(reference["content"] in memory_text, "引用文件缺少原始正文")
                    check(reference["note"] in memory_text, "引用文件缺少独立用户备注")
                check("城市步道地图" in overview, "总览缺少中文项目名称")
                steps.append("下载并解压 ZIP：章节、中文内容、来源、备注和三条顺序均通过")

            removed_ref_id = int(saved["items"][0]["id"])
            removed_memory_id = int(saved["items"][0]["memory_id"])
            request(
                base,
                f"/api/project-pack-references/{removed_ref_id}",
                method="DELETE",
            )
            remaining, _ = request(base, f"/api/project-packs/{pack_id}")
            source_memory, _ = request(base, f"/api/records/{removed_memory_id}")
            check(len(remaining["items"]) == 2, "移除引用后资料包仍有三条引用")
            check(source_memory["id"] == removed_memory_id, "移除引用时误删源记忆")
            steps.append("移除一条引用并重读源记忆：引用已移除，源记忆仍存在")
        finally:
            stop_server(process)

    return steps


def main() -> int:
    steps = run_smoke()
    report = [
        "# 项目资料包真实应用冒烟记录",
        "",
        "使用临时 SQLite 数据库启动 `memory-hub serve`，通过页面、搜索 API、资料包保存 API 和真实 ZIP 下载入口操作。",
        "",
        *[f"- {step}" for step in steps],
        "",
        "导出检查：解压下载文件并核对总览三章节、中文说明、标题、日期、来源网址、用户备注、原文正文和引用顺序。临时数据库与 ZIP 在验证后清理。",
        "",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(report), encoding="utf-8")
    print("\n".join(steps))
    print(f"记录：{REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
