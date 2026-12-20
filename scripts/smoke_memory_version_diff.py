#!/usr/bin/env python3
"""Smoke-test read-only version diffs through the real memory-hub CLI and API."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LINE_SEPARATOR = "\u2028"
ORIGINAL = LINE_SEPARATOR.join(
    (
        "青杉展馆开放时间：上午八点。",
        "每日开放前请提前预约。",
        "请从东门入场。",
    )
)
CORRECTED = LINE_SEPARATOR.join(
    (
        "青杉展馆开放时间：上午九点。",
        "开放后仍需提前预约。",
        "请从南门入场。",
        "保留预约短信以便核验。",
    )
)
UNRELATED = "独立事项：周五在图书馆归还借书。"
TITLE = "青杉展馆开放时间"
SOURCE_URL = "https://example.test/memory-version-diff"
SOURCE_FILE = "行程/新版.md"
MISSING_ID = 999999999


class SmokeFailure(RuntimeError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _command_prefix() -> list[str]:
    entrypoint = shutil.which("memory-hub")
    if entrypoint:
        return [entrypoint]
    return [sys.executable, "-m", "memory_hub"]


def _environment(database: Path, isolated_home: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    environment["HOME"] = str(isolated_home)
    environment["USERPROFILE"] = str(isolated_home)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    for variable in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        environment[variable] = str(isolated_home / variable.removeprefix("XDG_").lower())
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONUNBUFFERED"] = "1"
    return environment


def _run_cli(
    database: Path,
    isolated_home: Path,
    *arguments: str,
    stdin: str | None = None,
    allow_failure: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = [*_command_prefix(), "--db", str(database), *arguments]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_environment(database, isolated_home),
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SmokeFailure(f"CLI 子进程未能完成：{' '.join(arguments)}") from error
    if result.returncode != 0 and not allow_failure:
        raise SmokeFailure(
            f"CLI 命令失败（{' '.join(arguments)}，退出码 {result.returncode}）：\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def _json_output(result: subprocess.CompletedProcess[str], phase: str) -> object:
    try:
        return json.loads(result.stdout)
    except (TypeError, ValueError) as error:
        raise SmokeFailure(f"{phase} 未返回有效 JSON") from error


def _add_memory(
    database: Path,
    isolated_home: Path,
    content: str,
    title: str,
    source_url: str | None = None,
) -> int:
    arguments = ["add", content, "--title", title, "--json"]
    if source_url is not None:
        arguments.extend(("--source-url", source_url))
    payload = _json_output(_run_cli(database, isolated_home, *arguments), "新增记忆")
    _require(isinstance(payload, dict) and "id" in payload, "新增结果缺少记忆编号")
    try:
        return int(payload["id"])
    except (TypeError, ValueError) as error:
        raise SmokeFailure("新增结果中的记忆编号无效") from error


def _correct_memory(
    database: Path, isolated_home: Path, memory_id: int, content: str
) -> int:
    result = _run_cli(
        database,
        isolated_home,
        "correct",
        "--id",
        str(memory_id),
        stdin=f"{content}\n是\n",
    )
    _require("更正已保存。" in result.stdout, "真实 CLI 未确认更正已保存")
    _require(content in result.stdout, "更正流程未显示新版本正文")
    history = _history(database, isolated_home, memory_id)
    _require(len(history) >= 2, "更正后未创建历史版本")
    try:
        return int(history[-1]["id"])
    except (KeyError, TypeError, ValueError) as error:
        raise SmokeFailure("更正结果中的版本编号无效") from error


def _history(database: Path, isolated_home: Path, memory_id: int) -> list[dict[str, object]]:
    payload = _json_output(
        _run_cli(database, isolated_home, "history", str(memory_id), "--json"),
        "读取记忆版本历史",
    )
    _require(isinstance(payload, list), "版本历史结果格式异常")
    _require(all(isinstance(record, dict) for record in payload), "版本历史记录格式异常")
    return payload


def _logical_snapshot(database: Path) -> tuple[object, ...]:
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        schema = tuple(
            tuple(row)
            for row in connection.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
            )
        )
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
        rows = []
        for (table_name,) in tables:
            quoted_name = str(table_name).replace('"', '""')
            table_rows = connection.execute(f'SELECT * FROM "{quoted_name}"').fetchall()
            rows.append(
                (table_name, tuple(sorted((tuple(row) for row in table_rows), key=repr)))
            )
        return schema, *rows
    finally:
        connection.close()


def _sidecar_snapshot(database: Path) -> dict[str, bytes]:
    sidecars = set(database.parent.glob(f"{database.name}-*"))
    sidecars.update(
        Path(f"{database}{suffix}") for suffix in ("-wal", "-shm", "-journal")
    )
    return {path.name: path.read_bytes() for path in sidecars if path.exists()}


def _assert_json_diff(
    payload: object,
    memory_id: int,
    before_id: int,
    after_id: int,
    current_id: int,
    *,
    changed: bool,
) -> list[str]:
    _require(isinstance(payload, dict), "差异结果格式异常")
    for name in ("before", "after", "current"):
        _require(isinstance(payload.get(name), dict), f"差异结果缺少{name}版本")
    before = payload["before"]
    after = payload["after"]
    current = payload["current"]
    _require(payload.get("memory_id") == memory_id, "API 结果中的记忆编号错误")
    _require(before.get("id") == before_id, "对比前版本编号错误")
    _require(after.get("id") == after_id, "对比后版本编号错误")
    _require(current.get("id") == current_id, "当前版本编号错误")
    _require(payload.get("changed") is changed, "正文 changed 标记不正确")
    diff = payload.get("unified_diff")
    _require(
        isinstance(diff, list) and all(isinstance(line, str) for line in diff),
        "统一差异格式异常",
    )
    if changed:
        _require(before.get("content") == ORIGINAL, "API 对比前正文错误")
        _require(after.get("content") == CORRECTED, "API 对比后正文错误")
        expected = [
            f"--- #{before_id}",
            f"+++ #{after_id}",
            "@@ -1,3 +1,4 @@",
            f"-青杉展馆开放时间：上午八点。{LINE_SEPARATOR}",
            f"-每日开放前请提前预约。{LINE_SEPARATOR}",
            "-请从东门入场。",
            f"+青杉展馆开放时间：上午九点。{LINE_SEPARATOR}",
            f"+开放后仍需提前预约。{LINE_SEPARATOR}",
            f"+请从南门入场。{LINE_SEPARATOR}",
            "+保留预约短信以便核验。",
        ]
        _require(diff == expected, "多行差异未准确包含共享上下文、删除和新增行")
    else:
        _require(before_id != after_id, "无变化对比必须使用不同版本编号")
        _require(before.get("content") == after.get("content"), "无变化版本正文不相同")
        _require(diff == [], "相同正文应返回空统一差异")
    return diff


def _start_server(database: Path, isolated_home: Path) -> tuple[subprocess.Popen[str], str]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    process = subprocess.Popen(
        [
            *_command_prefix(),
            "--db",
            str(database),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=_environment(database, isolated_home),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stdout, stderr = process.communicate()
            raise SmokeFailure(f"memory-hub serve 提前退出：\n{stdout}\n{stderr}")
        try:
            with urlopen(base, timeout=0.3):
                pass
        except HTTPError:
            return process, base
        except (URLError, TimeoutError):
            time.sleep(0.05)
        else:
            return process, base
    _stop_server(process)
    raise SmokeFailure("memory-hub serve 未能在时限内启动")


def _stop_server(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    try:
        stdout, stderr = process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.terminate()
        stdout, stderr = process.communicate(timeout=5)
    _require(process.returncode in (0, -signal.SIGINT, 130), f"memory-hub serve 退出异常：{stdout}\n{stderr}")


def _get_json(url: str) -> dict[str, object]:
    try:
        with urlopen(url, timeout=3) as response:
            payload = json.load(response)
    except (OSError, ValueError) as error:
        raise SmokeFailure(f"API 请求失败：{url}") from error
    _require(isinstance(payload, dict), "API JSON 结果格式异常")
    return payload


def _get_error(url: str, status: int) -> dict[str, object]:
    try:
        with urlopen(url, timeout=3):
            raise SmokeFailure(f"API 请求意外成功，预期 HTTP {status}：{url}")
    except HTTPError as error:
        _require(error.code == status, f"API 状态码应为 {status}，实际为 {error.code}")
        try:
            payload = json.load(error)
        except ValueError as parse_error:
            raise SmokeFailure("API 错误响应不是有效 JSON") from parse_error
    _require(isinstance(payload, dict), "API 错误 JSON 格式异常")
    return payload


def _run_smoke(database: Path, isolated_home: Path) -> None:
    original_id = _add_memory(database, isolated_home, ORIGINAL, TITLE, SOURCE_URL)
    unrelated_id = _add_memory(database, isolated_home, UNRELATED, "独立事项")
    first_id = _correct_memory(database, isolated_home, original_id, CORRECTED)

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE notes SET source_url = NULL, source_file = ? WHERE id = ?",
            (SOURCE_FILE, first_id),
        )

    second_id = _correct_memory(database, isolated_home, first_id, CORRECTED)

    _require(
        len({original_id, first_id, second_id, unrelated_id}) == 4,
        "记录或版本编号并非互异",
    )
    history_before = _history(database, isolated_home, original_id)
    _require(len(history_before) == 3, "连续更正两次后应有三个历史版本")
    version_ids = [int(record["id"]) for record in history_before]
    _require(version_ids == [original_id, first_id, second_id], "历史版本顺序或编号不正确")
    _require(
        [record.get("supersedes_id") for record in history_before]
        == [None, original_id, first_id],
        "版本未通过 supersedes_id 连续连接",
    )
    _require(
        [record.get("is_current") for record in history_before] == [False, False, True],
        "当前版本标记不正确",
    )
    _require(
        [record.get("content") for record in history_before]
        == [ORIGINAL, CORRECTED, CORRECTED],
        "历史正文与夹具不符",
    )
    _require(unrelated_id != original_id, "独立记忆与对比记忆编号相同")

    history_before = _history(database, isolated_home, original_id)
    _require(history_before[0].get("source_url") == SOURCE_URL, "历史未保留初始来源网址")
    _require(history_before[1].get("source_url") is None, "对比后版本仍包含已删除来源网址")
    _require(
        history_before[1].get("source_file") == SOURCE_FILE,
        "历史未保留新增来源文件",
    )

    before_cli_database = _logical_snapshot(database)
    before_cli_database_bytes = database.read_bytes()
    before_cli_sidecars = _sidecar_snapshot(database)

    cli_changed = _json_output(
        _run_cli(
            database,
            isolated_home,
            "diff",
            str(original_id),
            str(original_id),
            str(first_id),
            "--json",
        ),
        "CLI 正文差异",
    )
    cli_diff = _assert_json_diff(
        cli_changed, original_id, original_id, first_id, second_id, changed=True
    )
    _require(
        cli_changed.get("source_changes")
        == {
            "removed": [
                {"field": "source_url", "label": "来源网址", "value": SOURCE_URL}
            ],
            "added": [
                {"field": "source_file", "label": "来源文件", "value": SOURCE_FILE}
            ],
        },
        "CLI JSON 未准确列出来源删增",
    )
    cli_unchanged = _json_output(
        _run_cli(
            database,
            isolated_home,
            "diff",
            str(original_id),
            str(first_id),
            str(second_id),
            "--json",
        ),
        "CLI 无变化差异",
    )
    _assert_json_diff(
        cli_unchanged, original_id, first_id, second_id, second_id, changed=False
    )

    text_diff = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(original_id),
        str(first_id),
    )
    _require("记忆编号：" in text_diff.stdout, "终端差异未显示可定位的记忆编号")
    _require("对比前创建时间：" in text_diff.stdout, "终端差异未显示对比前时间信息")
    _require("对比后更正时间：" in text_diff.stdout, "终端差异未显示对比后时间信息")
    _require("来源变化：" in text_diff.stdout, "终端差异未显示来源变化标题")
    _require(f"- 来源网址：{SOURCE_URL}" in text_diff.stdout, "终端差异未显示来源删除")
    _require(f"+ 来源文件：{SOURCE_FILE}" in text_diff.stdout, "终端差异未显示来源新增")
    _require("-每日开放前请提前预约。" in text_diff.stdout, "终端差异未显示中文正文删除行")
    _require("+开放后仍需提前预约。" in text_diff.stdout, "终端差异未显示中文正文新增行")
    _require("+保留预约短信以便核验。" in text_diff.stdout, "终端差异未显示新增正文行")

    same_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(first_id),
        str(second_id),
    )
    _require("两个版本的正文相同，没有差异。" in same_version.stdout, "同版差异未明确报告正文相同")
    _require("来源无变化。" in same_version.stdout, "同版差异未明确报告来源相同")
    _require("两个版本完全相同，无变化。" in same_version.stdout, "同版差异未提示无变化")

    foreign_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(original_id),
        str(unrelated_id),
        allow_failure=True,
    )
    missing_version = _run_cli(
        database,
        isolated_home,
        "diff",
        str(original_id),
        str(original_id),
        str(MISSING_ID),
        allow_failure=True,
    )
    for label, result, expected_message in (
        (
            "跨链差异",
            foreign_version,
            f"版本 #{unrelated_id} 不属于指定记忆 #{original_id}，无法比较。",
        ),
        ("缺失版本", missing_version, f"未找到版本 #{MISSING_ID}，无法比较。"),
    ):
        output = result.stdout + result.stderr
        _require(result.returncode != 0, f"{label}请求意外成功")
        _require(expected_message in output, f"{label}缺少清楚的 CLI 错误提示")
        _require("Traceback" not in output, f"{label}输出异常堆栈")
        _require(
            all(body not in output for body in (ORIGINAL, CORRECTED, UNRELATED)),
            f"{label}错误输出泄露了记忆正文",
        )

    _require(
        _logical_snapshot(database) == before_cli_database,
        "版本差异 CLI 查询修改了 SQLite 逻辑内容",
    )
    _require(
        database.read_bytes() == before_cli_database_bytes,
        "版本差异 CLI 查询改写了主数据库文件",
    )
    _require(
        _sidecar_snapshot(database) == before_cli_sidecars,
        "版本差异 CLI 查询改写或创建了 SQLite sidecar",
    )

    process, base = _start_server(database, isolated_home)
    try:
        before_api_database = _logical_snapshot(database)
        before_api_database_bytes = database.read_bytes()
        before_api_sidecars = _sidecar_snapshot(database)

        changed = _get_json(
            f"{base}/api/records/{original_id}/version-diff"
            f"?before={original_id}&after={first_id}"
        )
        api_diff = _assert_json_diff(
            changed, original_id, original_id, first_id, second_id, changed=True
        )
        unchanged = _get_json(
            f"{base}/api/records/{original_id}/version-diff"
            f"?before={first_id}&after={second_id}"
        )
        _assert_json_diff(
            unchanged, original_id, first_id, second_id, second_id, changed=False
        )
        _require(
            unchanged.get("message") == "两个版本的正文相同，没有差异。",
            "无变化 API 结果未说明正文相同",
        )

        missing = _get_error(
            f"{base}/api/records/{original_id}/version-diff"
            f"?before={original_id}&after={MISSING_ID}",
            404,
        )
        cross_memory = _get_error(
            f"{base}/api/records/{original_id}/version-diff"
            f"?before={original_id}&after={unrelated_id}",
            400,
        )
        for label, payload in (("缺失版本", missing), ("跨记忆版本", cross_memory)):
            rendered = json.dumps(payload, ensure_ascii=False)
            _require("error" in payload, f"{label} API 错误缺少 error 字段")
            _require(
                all(body not in rendered for body in (ORIGINAL, CORRECTED)),
                f"{label} API 错误泄露了记忆正文",
            )
        _require("找不到版本" in str(missing["error"]), "缺失版本错误信息不明确")
        _require("不属于指定记忆" in str(cross_memory["error"]), "跨记忆错误信息不明确")
        _require("同一条记忆更正链" in str(cross_memory["error"]), "跨记忆错误缺少更正链提示")

        after_history = _history(database, isolated_home, original_id)
        _require(after_history == history_before, "版本差异 API 查询修改了版本历史")
        _require(
            _logical_snapshot(database) == before_api_database,
            "版本差异 API 查询修改了 SQLite 逻辑内容",
        )
        _require(
            database.read_bytes() == before_api_database_bytes,
            "版本差异 API 查询改写了主数据库文件",
        )
        _require(
            _sidecar_snapshot(database) == before_api_sidecars,
            "版本差异 API 查询改写或创建了 SQLite sidecar",
        )
    finally:
        _stop_server(process)

    print("正式 CLI changed=true JSON：")
    print(json.dumps(cli_changed, ensure_ascii=False, separators=(",", ":")))
    print("正式 CLI changed=false JSON：")
    print(json.dumps(cli_unchanged, ensure_ascii=False, separators=(",", ":")))
    print("真实 memory-hub serve API changed=true unified_diff：")
    print(json.dumps(api_diff, ensure_ascii=False, separators=(",", ":")))
    print("真实 HTTP API changed=false、缺失版本 404、跨记忆 400 均通过；错误未泄漏正文。")
    print(f"差异版本链：#{original_id} → #{first_id} → #{second_id}（两次正式 CLI 更正）。")
    rendered_diff = "\n".join(cli_diff)
    print(f"逐行 diff：\n{rendered_diff}")
    print("正式 CLI 文本输出（来源、时间及正文差异）：")
    print(text_diff.stdout.rstrip())
    print("通过：CLI 同版比较明确报告正文和来源无变化；错误请求无正文泄漏。")
    print(
        "只读结论：API 查询前后版本历史、完整 SQLite schema/表快照、"
        "主数据库字节及 WAL/SHM/journal sidecar 均未变化。"
    )


def main() -> int:
    try:
        with TemporaryDirectory(prefix="memory-hub-version-diff-smoke-") as temporary_directory:
            root = Path(temporary_directory)
            isolated_home = root / "home"
            isolated_home.mkdir()
            database = root / "memory.sqlite3"
            _run_smoke(database, isolated_home)
    except SmokeFailure as error:
        print(f"未通过：{error}", file=sys.stderr)
        return 1
    print("通过：版本差异 CLI + HTTP 端到端检查全部完成（仅使用临时数据库）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
