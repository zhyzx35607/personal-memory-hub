#!/usr/bin/env python3
"""通过真实 CLI 和临时 SQLite 验证往年今日回顾。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run_cli(database: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "memory_hub", "--db", str(database), *arguments]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), environment.get("PYTHONPATH", "")) if part
    )
    environment["PYTHONUTF8"] = "1"
    environment["TZ"] = "UTC"
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"CLI command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def add_memory(database: Path, title: str, capture_date: date) -> int:
    result = run_cli(
        database,
        "add",
        f"Synthetic smoke record for {title}.",
        "--title",
        title,
        "--created-at",
        f"{capture_date.isoformat()}T12:00:00+00:00",
        "--json",
    )
    record = json.loads(result.stdout)
    if record.get("title") != title:
        raise AssertionError(f"CLI did not persist the requested smoke title: {title}")
    return int(record["id"])


def matching_date_after(month: int, day: int, year: int, direction: int) -> date:
    for offset in range(1, 9):
        candidate_year = year + direction * offset
        if candidate_year < 1:
            break
        try:
            return date(candidate_year, month, day)
        except ValueError:
            continue
    raise AssertionError(f"No matching calendar date found near year {year}")


def check_default_date(database: Path, today: date) -> None:
    historical = matching_date_after(today.month, today.day, today.year, -1)
    future = matching_date_after(today.month, today.day, today.year, 1)
    records = {
        "default historical": historical,
        "default current year": today,
        "default future year": future,
        "default adjacent before": historical - timedelta(days=1),
        "default adjacent after": historical + timedelta(days=1),
    }
    for title, capture_date in records.items():
        add_memory(database, title, capture_date)

    result = run_cli(database, "on-this-day")
    expected = f"往年今日：{today.isoformat()}，共 1 条记忆"
    if expected not in result.stdout:
        raise AssertionError("Default CLI review did not use today's date or return one match")
    if f"{historical.year} 年" not in result.stdout:
        raise AssertionError("Default CLI review did not group its historical match by year")
    if "default historical" not in result.stdout:
        raise AssertionError("Default CLI review omitted the historical same-day record")
    for title in records.keys() - {"default historical"}:
        if title in result.stdout:
            raise AssertionError(f"Default CLI review included excluded record: {title}")


def check_specified_date(database: Path, current_year: int) -> None:
    review_date = date(current_year - 1, 6, 12)
    historical_dates = (date(current_year - 2, 6, 12), date(current_year - 3, 6, 12))
    records = {
        "specified older year": historical_dates[1],
        "specified newer historical year": historical_dates[0],
        "specified target year": review_date,
        "specified current year": date(current_year, 6, 12),
        "specified future year": date(current_year + 1, 6, 12),
        "specified adjacent before": historical_dates[0] - timedelta(days=1),
        "specified adjacent after": historical_dates[0] + timedelta(days=1),
    }
    for title, capture_date in records.items():
        add_memory(database, title, capture_date)

    result = run_cli(database, "on-this-day", "--date", review_date.isoformat())
    expected = f"往年今日：{review_date.isoformat()}，共 2 条记忆"
    if expected not in result.stdout:
        raise AssertionError("Specified-date CLI review returned an unexpected date or count")
    displayed_years = [int(year) for year in re.findall(r"(?m)^(\d{4}) 年$", result.stdout)]
    expected_years = [historical_dates[0].year, historical_dates[1].year]
    if displayed_years != expected_years:
        raise AssertionError(
            f"CLI year groups differ: expected {expected_years}, got {displayed_years}"
        )
    for title in ("specified older year", "specified newer historical year"):
        if title not in result.stdout:
            raise AssertionError(f"Specified-date CLI review omitted historical record: {title}")
    for title in records.keys() - {
        "specified older year",
        "specified newer historical year",
    }:
        if title in result.stdout:
            raise AssertionError(f"Specified-date CLI review included excluded record: {title}")


def check_empty_result(database: Path) -> None:
    result = run_cli(database, "on-this-day", "--date", "2020-07-01")
    if "未找到 2020-07-01 之前年份的往年今日记忆。" not in result.stdout:
        raise AssertionError("Empty CLI review did not display its Chinese empty-state message")


def check_leap_day(database: Path) -> None:
    add_memory(database, "leap day match", date(2020, 2, 29))
    add_memory(database, "leap day adjacent before", date(2020, 2, 28))
    add_memory(database, "leap day adjacent after", date(2020, 3, 1))
    add_memory(database, "non-leap year February end", date(2021, 2, 28))

    result = run_cli(database, "on-this-day", "--date", "2024-02-29")
    if "往年今日：2024-02-29，共 1 条记忆" not in result.stdout:
        raise AssertionError("Leap-day CLI review returned an unexpected date or count")
    if "2020 年" not in result.stdout or "leap day match" not in result.stdout:
        raise AssertionError("Leap-day CLI review omitted the historical February 29 record")
    for title in (
        "leap day adjacent before",
        "leap day adjacent after",
        "non-leap year February end",
    ):
        if title in result.stdout:
            raise AssertionError(f"Leap-day CLI review included a non-match: {title}")


def main() -> int:
    today = datetime.now(timezone.utc).date()
    with TemporaryDirectory(prefix="memory-hub-on-this-day-") as directory:
        root = Path(directory)
        check_default_date(root / "default.sqlite3", today)
        check_specified_date(root / "specified.sqlite3", today.year)
        check_empty_result(root / "empty.sqlite3")
        check_leap_day(root / "leap-day.sqlite3")

    print("往年今日冒烟检查通过：真实 CLI、临时 SQLite、日期边界与闰日场景。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
