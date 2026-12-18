#!/usr/bin/env python3
"""通过隔离的正式 CLI 验证按记录日期浏览记忆。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TIMEZONE = "Asia/Shanghai"
DAY = "2026-12-09"
WEEK_START = "2026-12-07"
WEEK_END = "2026-12-13"
FIXTURES = (
    ("before", "周前一微秒", "2026-12-06T23:59:59.999999+08:00"),
    ("end", "周末最后一微秒", "2026-12-13T23:59:59.999999+08:00"),
    ("late", "同日晚时刻", "2026-12-09T08:00:00.900001+00:00"),
    ("start", "周初零点", "2026-12-07T00:00:00+08:00"),
    ("tie", "同一时刻后写入", "2026-12-09T16:00:00.900001+08:00"),
    ("middle", "混合时区中间时刻", "2026-12-09T03:00:00.500001-05:00"),
    ("early", "同日早时刻", "2026-12-09T16:00:00.100001+08:00"),
    ("after", "下周零点", "2026-12-14T00:00:00+08:00"),
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run_cli(database: Path, *arguments: str) -> str:
    command = [sys.executable, "-m", "personal_memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment.update(
        {
            "PYTHONPATH": str(ROOT / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "TZ": "UTC",
            "HOME": str(database.parent / "home"),
            "XDG_DATA_HOME": str(database.parent / "data"),
            "XDG_CONFIG_HOME": str(database.parent / "config"),
            "XDG_CACHE_HOME": str(database.parent / "cache"),
            "MEMORY_HUB_DB": str(database),
            "TMPDIR": str(database.parent),
        }
    )
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI 执行失败：{' '.join(command)}\n"
            f"退出码：{result.returncode}\n标准输出：\n{result.stdout}\n"
            f"标准错误：\n{result.stderr}"
        )
    return result.stdout


def run_json(database: Path, *arguments: str) -> dict[str, object]:
    payload = json.loads(run_cli(database, *arguments, "--json"))
    require(isinstance(payload, dict), "CLI JSON 输出必须为对象")
    return payload


def check_timeline(
    database: Path,
    originals: dict[str, dict[str, object]],
    after: str,
    before: str,
    expected_keys: tuple[str, ...],
    expected_dates: tuple[str, ...],
) -> None:
    arguments = ("timeline", "--after", after, "--before", before, "--timezone", TIMEZONE)
    timeline = run_json(database, *arguments)
    require(timeline.get("basis") == "capture", "时间线未按记录日期查询")
    require(timeline.get("count") == len(expected_keys), "日期范围内的记忆数量不正确")
    groups = timeline["groups"]
    require(
        tuple(group["date"] for group in groups) == expected_dates,
        "时间线日期分组或日期顺序不正确",
    )
    records = [record for group in groups for record in group["results"]]
    expected_ids = [originals[key]["id"] for key in expected_keys]
    require(
        [record["id"] for record in records] == expected_ids,
        "记录未按真实时刻升序排列，或同一时刻未按编号稳定排序",
    )
    for key, record in zip(expected_keys, records):
        original = originals[key]
        require(
            all(record.get(field) == value for field, value in original.items()),
            f"时间线改变了原始记录内容或元数据：{key}",
        )
        local_timestamp = datetime.fromisoformat(str(original["created_at"])).astimezone(
            ZoneInfo(TIMEZONE)
        )
        require(
            record.get("effective_date") == local_timestamp.date().isoformat()
            and record.get("timeline_date_source") == "capture",
            f"记录未按所选时区的记录日期分组：{key}",
        )

    text = run_cli(database, *arguments)
    require(f"按记录日期排列：共 {len(expected_keys)} 条记忆" in text, "缺少中文数量提示")
    matches = list(re.finditer(r"^#(\d+)  .*", text, re.MULTILINE))
    require(
        [int(match.group(1)) for match in matches] == expected_ids,
        "文本时间线的编号或记录顺序与 JSON 不一致",
    )
    for index, key in enumerate(expected_keys):
        original = originals[key]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[matches[index].start() : end]
        require(str(original["title"]) in matches[index].group(), f"编号与标题不对应：{key}")
        require(f"来源网址：{original['source_url']}" in block, f"编号与来源不对应：{key}")
        body = "  " + str(original["content"]).replace("\n", "\n  ")
        require(body in block, f"文本时间线未保留完整中文正文：{key}")
        local_timestamp = datetime.fromisoformat(str(original["created_at"])).astimezone(
            ZoneInfo(TIMEZONE)
        )
        timestamp = local_timestamp.strftime("%Y-%m-%d %H:%M:%S")
        require(
            timestamp in matches[index].group() and "+08:00" in matches[index].group(),
            f"记录时间的时区或秒级精度不正确：{key}",
        )


def main() -> int:
    with TemporaryDirectory(
        prefix="memory-date-timeline-", dir=os.environ.get("TMPDIR")
    ) as temporary:
        database = Path(temporary) / "timeline.sqlite3"
        originals: dict[str, dict[str, object]] = {}
        for key, title, created_at in FIXTURES:
            content = f"{title}的原始正文：中文、标点与时间保持不变。\n第二行唯一标记：{key}。"
            source_url = f"https://example.test/memory-date-timeline/{key}"
            original = run_json(
                database,
                "add",
                content,
                "--title",
                title,
                "--tag",
                "日期时间线烟测",
                "--source-url",
                source_url,
                "--created-at",
                created_at,
            )
            require(
                original.get("title") == title
                and original.get("content") == content
                and original.get("source_url") == source_url
                and original.get("created_at") == created_at,
                f"正式 add 命令未保留输入：{key}",
            )
            require(isinstance(original.get("id"), int), f"新增记录没有有效编号：{key}")
            originals[key] = original
        require(len({record["id"] for record in originals.values()}) == 8, "新增记录编号重复")
        baseline = database.read_bytes()

        check_timeline(database, originals, DAY, DAY, ("early", "middle", "late", "tie"), (DAY,))
        print(f"单日通过：{DAY}，混合偏移、微秒顺序与同一时刻编号稳定。")
        check_timeline(
            database,
            originals,
            WEEK_START,
            WEEK_END,
            ("start", "early", "middle", "late", "tie", "end"),
            (WEEK_START, DAY, WEEK_END),
        )
        print(f"一周通过：{WEEK_START} 至 {WEEK_END}，包含两端且排除范围外一微秒。")

        empty_arguments = (
            "timeline",
            "--after",
            "2026-12-08",
            "--before",
            "2026-12-08",
            "--timezone",
            TIMEZONE,
        )
        empty = run_json(database, *empty_arguments)
        require(empty.get("count") == 0 and empty.get("groups") == [], "空日期范围返回了记忆")
        require(
            "未找到匹配的记忆。" in run_cli(database, *empty_arguments),
            "空日期范围缺少清晰的中文提示",
        )
        require(database.read_bytes() == baseline, "只读时间线浏览改变了数据库文件字节")
        print("空结果提示与时间线只读浏览的数据库字节不变性通过。")

        for key, original in originals.items():
            identifier = str(original["id"])
            require(
                run_json(database, "show", identifier) == original,
                f"show 编号与原始记录不对应或记录发生变化：{key}",
            )
            context = run_json(database, "source-context", identifier)
            require(
                context.get("source_field") == "source_url"
                and context.get("source_value") == original["source_url"]
                and context.get("records") == [original],
                f"source-context 编号、来源与原始记录不对应：{key}",
            )
        print("全部编号的 show/source-context 与原始记录和来源对应通过。")

    print("日期时间线烟测通过，临时数据已清理。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"日期时间线烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
