"""Run an end-to-end smoke check for browser duplicate review and merge."""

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
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT / "src"), env.get("PYTHONPATH", "")) if value
    )
    return env


def run_cli(database: Path, *arguments: str) -> object:
    result = subprocess.run(
        [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments],
        cwd=ROOT,
        env=environment(),
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    )
    return json.loads(result.stdout)


def request_json(
    base: str, path: str, method: str = "GET", payload: dict[str, object] | None = None
) -> object:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = Request(
        base + path,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method=method,
    )
    try:
        with urlopen(request, timeout=5) as response:
            assert response.status in (200, 201)
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {path} 返回 HTTP {error.code}: {detail}") from error


def start_app(database: Path) -> tuple[subprocess.Popen[bytes], str]:
    process = subprocess.Popen(
        [
            sys.executable, "-u", "-m", "memory_hub", "--db", str(database), "serve",
            "--host", "127.0.0.1", "--port", "0",
        ],
        cwd=ROOT,
        env=environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    startup_line = ""
    try:
        ready = select.select([process.stdout], [], [], 30)[0]
        startup_line = process.stdout.readline().decode("utf-8", errors="replace") if ready else ""
        match = re.search(r"http://127\.0\.0\.1:(\d+)", startup_line)
        if match is None:
            raise RuntimeError("未收到网页服务地址")

        base = f"http://127.0.0.1:{match.group(1)}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("网页服务进程提前退出")
            try:
                request_json(base, "/api/search")
                return process, base
            except (URLError, TimeoutError, OSError):
                time.sleep(0.1)
        raise RuntimeError("网页服务未能及时响应")
    except BaseException as error:
        # Every failed startup path must stop and reap the child before reading pipes.
        stop_app(process)
        details = process.stderr.read().decode("utf-8", errors="replace").strip()
        process.stdout.close()
        process.stderr.close()
        if isinstance(error, Exception):
            raise RuntimeError(
                f"memory-hub 网页服务启动失败：{startup_line.strip()} {details} ({error})"
            ) from error
        raise


def stop_app(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()


def get_page(base: str, path: str) -> str:
    with urlopen(base + path, timeout=5) as response:
        assert response.status == 200
        return response.read().decode("utf-8")


def matching_groups(groups: list[dict[str, object]], ids: set[int]) -> bool:
    return any(
        {int(record["id"]) for record in group["records"]} == ids
        for group in groups
    )


def main() -> None:
    with TemporaryDirectory(prefix=".smoke-duplicate-review-", dir=ROOT) as directory:
        database = Path(directory) / "memory.db"
        first = run_cli(
            database,
            "add",
            "Each Friday, rotate the archive backup and verify a restore from the saved copy.",
            "--title", "Friday archive backup runbook",
            "--tag", "field-notes",
            "--source-url", "https://example.com/backup-runbook",
            "--json",
        )
        second = run_cli(
            database,
            "add",
            "On Friday, rotate the archive backup and verify restoring the saved copy.",
            "--title", "Archive backup Friday checklist",
            "--tag", "backup-checklist",
            "--source-url", "https://example.com/restore-checklist",
            "--json",
        )
        other_first = run_cli(
            database,
            "add",
            "Each Monday, review the launch checklist and confirm the project owner before sending the update.",
            "--title", "Monday launch review",
            "--tag", "team-meeting",
            "--source-url", "https://example.com/launch-review",
            "--json",
        )
        other_second = run_cli(
            database,
            "add",
            "On Monday, review the launch checklist and confirm the project owner before sharing the update.",
            "--title", "Launch checklist Monday review",
            "--tag", "release-review",
            "--source-url", "https://example.com/launch-checklist",
            "--json",
        )
        first_id, second_id = int(first["id"]), int(second["id"])
        other_ids = {int(other_first["id"]), int(other_second["id"])}
        primary_ids = {first_id, second_id}

        server, base = start_app(database)
        try:
            page = get_page(base, "/duplicates")
            assert "相似记忆审阅" in page
            assert "原文" in page and "确认合并" in page

            groups = request_json(base, "/api/duplicates")
            assert matching_groups(groups, primary_ids), "未找到周五备份候选组"
            assert matching_groups(groups, other_ids), "未找到周一发布候选组"
            primary = next(
                group for group in groups
                if {int(record["id"]) for record in group["records"]} == primary_ids
            )
            assert primary["snippet_left"] and primary["snippet_right"], "候选组缺少相似原文片段"
            assert {record["content"] for record in primary["records"]} == {
                first["content"], second["content"],
            }

            by_query = request_json(
                base, "/api/duplicates?" + urlencode({"q": "archive backup Friday"})
            )
            assert matching_groups(by_query, primary_ids)
            assert not matching_groups(by_query, other_ids), "关键词筛选没有缩小候选范围"
            by_tag = request_json(
                base, "/api/duplicates?" + urlencode({"tag": "field-notes"})
            )
            assert matching_groups(by_tag, primary_ids)
            assert not matching_groups(by_tag, other_ids), "标签筛选没有缩小候选范围"

            final_content = (
                "Every Friday, rotate the archive backup and verify a restore from the saved copy. "
                "Use the restore checklist when validating recovery."
            )
            merged = request_json(
                base,
                "/api/duplicates/merge",
                "POST",
                {"keep_id": first_id, "merge_ids": [second_id], "content": final_content},
            )
            assert merged["record"]["id"] == first_id
            assert merged["record"]["content"] == final_content

            detail = request_json(base, f"/api/records/{first_id}")
            assert {"field-notes", "backup-checklist"} <= set(detail["tags"])
            source_text = json.dumps(detail["merged_sources"], ensure_ascii=False)
            assert "https://example.com/backup-runbook" in source_text
            assert "https://example.com/restore-checklist" in source_text
            assert first["content"] in source_text and second["content"] in source_text

            search = request_json(
                base, "/api/search?" + urlencode({"q": "archive backup Friday"})
            )
            assert [int(record["id"]) for record in search["results"]] == [first_id]
            remaining = request_json(base, "/api/duplicates")
            assert not matching_groups(remaining, primary_ids)
        finally:
            stop_app(server)

    print("相似记忆候选筛选、人工确认合并、来源保留及合并后搜索烟雾验证通过。")


if __name__ == "__main__":
    main()
