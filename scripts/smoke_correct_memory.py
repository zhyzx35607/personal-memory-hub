#!/usr/bin/env python3
"""Exercise interactive memory correction through the real module CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from memory_hub.store import MemoryStore  # noqa: E402

KEYWORD = "smokecorrecttoken"


class SmokeFailure(RuntimeError):
    pass


def _environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment.pop("MEMORY_HUB_DB", None)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    return environment


def _run_cli(
    database: Path,
    *arguments: str,
    stdin: str | None = None,
    phase: str,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=_environment(),
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SmokeFailure(f"{phase} CLI 未能完成") from error
    if result.returncode != 0:
        raise SmokeFailure(f"{phase} CLI 退出码异常")
    return result


def _search_ids(database: Path, query: str) -> list[int]:
    result = _run_cli(database, "search", query, "--json", phase="搜索")
    try:
        payload = json.loads(result.stdout)
    except (TypeError, ValueError) as error:
        raise SmokeFailure("搜索未返回有效 JSON") from error
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise SmokeFailure("搜索结果格式异常")
    try:
        return [int(item["id"]) for item in payload]
    except (KeyError, TypeError, ValueError) as error:
        raise SmokeFailure("搜索结果缺少记忆编号") from error


def _snapshot(database: Path, identifiers: list[int]) -> dict[int, dict[str, object]]:
    store = MemoryStore(database)
    snapshots: dict[int, dict[str, object]] = {}
    try:
        for identifier in identifiers:
            record = store.get(identifier)
            if record is None:
                raise SmokeFailure("测试记忆未能读取")
            snapshots[identifier] = record
    finally:
        store.close()
    return snapshots


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


def _seed_database(
    database: Path,
    *,
    target_content: str,
    other_content: str,
) -> tuple[int, int, int]:
    store = MemoryStore(database)
    try:
        other = store.add(
            other_content,
            title="Smoke correction alternate result",
            tags=["smoke-correction"],
        )
        target = store.add(
            target_content,
            title="Smoke correction selected result",
            tags=["smoke-correction", "preserve-tag"],
            people=["Smoke Correction Person"],
            project="Smoke Correction Project",
            source_url="https://example.invalid/smoke-correction",
            folder_path="smoke/correction",
            created_at="2026-01-02T03:04:05+00:00",
            source_conversation_id="smoke-conversation-1",
            source_conversation_branch="smoke-branch-1",
            source_file="smoke-correction.txt",
            conversation_messages=[{"role": "user", "content": "metadata sentinel"}],
        )
        unrelated = store.add(
            "An unrelated smoke record without the search token.",
            title="Smoke correction unrelated result",
            tags=["smoke-correction"],
        )
        return int(target["id"]), int(other["id"]), int(unrelated["id"])
    finally:
        store.close()


def _correct_interactively(
    database: Path,
    *,
    target_id: int,
    query: str,
    replacement: str,
    confirm: bool,
) -> str:
    identifiers = _search_ids(database, query)
    _require(target_id in identifiers, "CLI 搜索未找到目标记忆")
    selection = identifiers.index(target_id) + 1
    answers = f"{selection}\n{replacement}\n{'是' if confirm else '否'}\n"
    result = _run_cli(
        database,
        "correct",
        query,
        stdin=answers,
        phase="交互修正",
    )
    return result.stdout


def _assert_cli_preview(
    output: str,
    *,
    original: str,
    replacement: str,
    cancelled: bool,
) -> None:
    _require(original in output, "交互流程未显示所选记忆的完整原文")
    _require(replacement in output, "交互流程未显示修正预览")
    _require(
        "预览" in output.casefold() or "preview" in output.casefold(),
        "交互流程未提供修正预览提示",
    )
    if cancelled:
        _require(
            "取消" in output or "cancel" in output.casefold(),
            "交互流程未确认取消结果",
        )


def _run_accept_flow(accepted_db: Path, cancelled_db: Path) -> None:
    accepted_original = (
        f"{KEYWORD} acceptance target: the original text includes a distinctive ending "
        "that must be shown in full when selected. FULL_ORIGINAL_SENTINEL_81."
    )
    accepted_other = f"{KEYWORD} alternate matching memory must remain unchanged."
    accepted_replacement = (
        f"{KEYWORD} acceptance target: corrected text is now accurate. "
        "FULL_REPLACEMENT_SENTINEL_82."
    )
    cancelled_original = f"{KEYWORD} cancellation target: preserve this original text."
    cancelled_other = f"{KEYWORD} cancellation alternate memory remains unchanged."
    cancelled_replacement = f"{KEYWORD} cancellation proposal must never be saved."

    accepted_target_id, accepted_other_id, accepted_unrelated_id = _seed_database(
        accepted_db,
        target_content=accepted_original,
        other_content=accepted_other,
    )
    cancelled_target_id, cancelled_other_id, cancelled_unrelated_id = _seed_database(
        cancelled_db,
        target_content=cancelled_original,
        other_content=cancelled_other,
    )

    accepted_before = _snapshot(
        accepted_db, [accepted_target_id, accepted_other_id, accepted_unrelated_id]
    )
    cancelled_before = _snapshot(
        cancelled_db, [cancelled_target_id, cancelled_other_id, cancelled_unrelated_id]
    )

    accepted_output = _correct_interactively(
        accepted_db,
        target_id=accepted_target_id,
        query=KEYWORD,
        replacement=accepted_replacement,
        confirm=True,
    )
    _assert_cli_preview(
        accepted_output,
        original=accepted_original,
        replacement=accepted_replacement,
        cancelled=False,
    )
    print("通过：真实 CLI 搜索、结果序号选择与完整原文预览。")

    accepted_read = _run_cli(
        accepted_db, "show", str(accepted_target_id), "--json", phase="重启读取"
    )
    try:
        updated = json.loads(accepted_read.stdout)
    except (TypeError, ValueError) as error:
        raise SmokeFailure("新进程读取未返回有效 JSON") from error
    _require(
        isinstance(updated, dict) and updated.get("content") == accepted_replacement,
        "新进程未读取到已保存的修正正文",
    )
    expected_target = dict(accepted_before[accepted_target_id])
    expected_target["content"] = accepted_replacement
    expected_target["updated_at"] = updated.get("updated_at")
    _require(updated == expected_target, "修正意外更改了目标记忆的其他字段")
    print("通过：确认保存已跨进程持久化，目标记录元数据保持不变。")
    _require(
        set(_search_ids(accepted_db, KEYWORD))
        == {accepted_target_id, accepted_other_id},
        "修正后真实 CLI 搜索结果异常",
    )
    _require(
        _search_ids(accepted_db, "FULL_REPLACEMENT_SENTINEL_82") == [accepted_target_id],
        "保存后未能立即按更正后的正文搜索到目标记忆",
    )
    _require(
        accepted_target_id not in _search_ids(accepted_db, "distinctive"),
        "更正后搜索仍返回只存在于原文的目标记忆",
    )

    accepted_after = _snapshot(
        accepted_db, [accepted_target_id, accepted_other_id, accepted_unrelated_id]
    )
    _require(
        accepted_after[accepted_other_id] == accepted_before[accepted_other_id]
        and accepted_after[accepted_unrelated_id] == accepted_before[accepted_unrelated_id],
        "修正流程改动了其他记忆",
    )
    cancelled_unchanged = _snapshot(
        cancelled_db, [cancelled_target_id, cancelled_other_id, cancelled_unrelated_id]
    )
    _require(cancelled_unchanged == cancelled_before, "另一个 SQLite 库受到保存流程影响")
    print("通过：其他记录及第二个 SQLite 库均保持不变。")

    cancelled_output = _correct_interactively(
        cancelled_db,
        target_id=cancelled_target_id,
        query=KEYWORD,
        replacement=cancelled_replacement,
        confirm=False,
    )
    _assert_cli_preview(
        cancelled_output,
        original=cancelled_original,
        replacement=cancelled_replacement,
        cancelled=True,
    )
    cancelled_after = _snapshot(
        cancelled_db, [cancelled_target_id, cancelled_other_id, cancelled_unrelated_id]
    )
    _require(cancelled_after == cancelled_before, "取消流程意外改动了记忆")
    print("通过：拒绝确认后，数据库快照完全不变。")


def main() -> int:
    try:
        with TemporaryDirectory(prefix="memory-hub-correct-smoke-") as temporary_directory:
            root = Path(temporary_directory)
            _run_accept_flow(root / "accepted.sqlite3", root / "cancelled.sqlite3")
    except SmokeFailure as error:
        print(f"未通过：{error}", file=sys.stderr)
        return 1
    print("通过：所有独立验收检查完成（内容已脱敏）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
