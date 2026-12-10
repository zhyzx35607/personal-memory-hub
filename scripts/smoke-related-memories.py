"""验证真实服务可以推荐、打开并隐藏相关记忆。"""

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
STARTUP_TIMEOUT_SECONDS = 30
HTTP_TIMEOUT_SECONDS = 10


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if value
    )
    return env


def run_cli(database: Path, *arguments: str) -> dict[str, object]:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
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
) -> dict[str, object]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method=method,
    )
    try:
        with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            assert response.status == 200
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {path} 返回 HTTP {error.code}: {detail}") from error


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
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    ready = select.select([process.stdout], [], [], STARTUP_TIMEOUT_SECONDS)[0]
    startup_line = process.stdout.readline().decode("utf-8", errors="replace") if ready else ""
    match = re.search(r"http://127\.0\.0\.1:(\d+)", startup_line)
    if match is None:
        stop_app(process)
        details = process.stderr.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"记忆服务启动失败：{startup_line.strip()} {details.strip()}")

    base = f"http://127.0.0.1:{match.group(1)}"
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            details = process.stderr.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"记忆服务启动失败：{details.strip()}")
        try:
            request_json(base, "/api/search")
            return process, base
        except (URLError, TimeoutError, OSError):
            time.sleep(0.1)
    stop_app(process)
    details = process.stderr.read().decode("utf-8", errors="replace")
    raise RuntimeError(f"记忆服务未能及时启动：{details.strip()}")


def stop_app(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def get_page(base: str, path: str) -> str:
    with urlopen(base + path, timeout=HTTP_TIMEOUT_SECONDS) as response:
        assert response.status == 200
        return response.read().decode("utf-8")


def main() -> int:
    with TemporaryDirectory(prefix=".smoke-related-memories-", dir=ROOT) as directory:
        database = Path(directory) / "memories.sqlite3"
        server, base = start_app(database)
        try:
            current = run_cli(
                database,
                "add",
                "计划五月去杭州骑行，路线经过西湖和龙井村，需要比较坡度并安排补水点。",
                "--title",
                "杭州周末骑行计划",
                "--tag",
                "杭州骑行",
                "--tag",
                "周末计划",
                "--json",
            )
            old_route = run_cli(
                database,
                "add",
                "上次杭州骑行复盘记录了西湖到龙井村的路线、坡度和补水点，适合下次周末参考。",
                "--title",
                "西湖到龙井村骑行复盘",
                "--tag",
                "路线复盘",
                "--json",
            )
            old_gear = run_cli(
                database,
                "add",
                "杭州骑行出发前检查头盔、车灯和补水，长距离路线带上备用内胎。",
                "--title",
                "杭州骑行装备清单",
                "--tag",
                "装备清单",
                "--json",
            )
            isolated = run_cli(
                database,
                "add",
                "火星探测器记录木卫二光谱观测与冰层取样结果。",
                "--title",
                "木卫二光谱观测",
                "--tag",
                "天文",
                "--json",
            )
            unrelated = run_cli(
                database,
                "add",
                "番茄牛腩需要先煸炒番茄，再加入炖好的牛腩和少量盐调味。",
                "--title",
                "番茄牛腩做法",
                "--tag",
                "家常菜",
                "--json",
            )

            current_id = int(current["id"])
            route_id = int(old_route["id"])
            gear_id = int(old_gear["id"])
            unrelated_id = int(unrelated["id"])
            isolated_id = int(isolated["id"])

            detail_page = get_page(base, f"/records/{current_id}")
            assert "related-memories" in detail_page and "相关记忆" in detail_page
            assert "打开原记忆" in detail_page and "隐藏" in detail_page
            assert "for (const value of memory.tags || [])" in detail_page
            assert "tag.textContent = `#${value}`;" in detail_page
            assert "open.href = `/records/${memory.id}`;" in detail_page

            response = request_json(base, f"/api/records/{current_id}/related-memories")
            recommendations = response["results"]
            recommended_ids = {int(item["id"]) for item in recommendations}
            assert route_id in recommended_ids, "详情页没有推荐相关的西湖骑行复盘"
            assert gear_id in recommended_ids, "详情页没有推荐相关的杭州骑行装备记录"
            assert unrelated_id not in recommended_ids, "无关的番茄牛腩记录出现在推荐中"

            route = next(item for item in recommendations if int(item["id"]) == route_id)
            assert route["title"] == "西湖到龙井村骑行复盘"
            assert route["created_at"], "推荐列表没有记录日期"
            assert route["match_summary"], "推荐列表没有匹配摘要"
            assert route["tags"] == ["路线复盘"]

            href_match = re.search(r"open\.href = `([^`]+)`;", detail_page)
            assert href_match is not None
            detail_path = href_match.group(1).replace("${memory.id}", str(route_id))
            assert detail_path == f"/records/{route_id}"
            related_page = get_page(base, detail_path)
            assert "related-memories" in related_page
            original = request_json(base, f"/api/records/{route_id}")
            assert original["id"] == route_id
            assert original["title"] == "西湖到龙井村骑行复盘"
            assert "龙井村" in original["content"]

            isolated_page = get_page(base, f"/records/{isolated_id}")
            empty = request_json(base, f"/api/records/{isolated_id}/related-memories")
            assert empty["results"] == [], "无明显相关项时不应生成虚假推荐"
            assert "暂时没有找到相关记忆。" in isolated_page

            hidden = request_json(
                base,
                f"/api/records/{current_id}/related-memories/{gear_id}",
                "DELETE",
            )
            assert hidden["hidden"] is True
            after_hide = request_json(base, f"/api/records/{current_id}/related-memories")
            remaining_ids = {int(item["id"]) for item in after_hide["results"]}
            assert gear_id not in remaining_ids
            assert route_id in remaining_ids
        finally:
            stop_app(server)

    print("真实服务已展示相关记忆、打开原记录，并隐藏指定推荐。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
