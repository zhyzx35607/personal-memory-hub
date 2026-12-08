"""Functional persistence and export checks for editable project handover packs."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from memory_hub.project_packs import ProjectPackStore
from memory_hub.store import MemoryStore


def test_project_pack_survives_reopen_and_exports_ordered_memory_snapshots(tmp_path: Path) -> None:
    database = tmp_path / "project-packs.sqlite3"
    memories = MemoryStore(database)
    decisions = memories.add(
        "团队决定先完成离线导出，再安排试点。",
        title="导出优先级",
        source_url="https://example.org/meeting/export-priority",
        created_at="2026-10-12T09:00:00+00:00",
        project="星桥迁移",
    )
    background = memories.add(
        "星桥迁移用于把旧版服务迁至新的本地存储架构。",
        title="项目由来",
        source_url="https://example.org/notes/bridge-background",
        created_at="2026-10-10T09:00:00+00:00",
        project="星桥迁移",
    )
    next_step = memories.add(
        "整理试点客户名单，并在周五前确认联络人。",
        title="试点待办",
        source_url="https://example.org/tasks/pilot-list",
        created_at="2026-10-14T09:00:00+00:00",
        project="星桥迁移",
    )

    packs = ProjectPackStore(database)
    pack = packs.create("星桥迁移交接", description="供新负责人快速了解迁移范围")
    packs.add_memory(pack["id"], decisions["id"], note="会上已达成一致。")
    packs.add_memory(pack["id"], background["id"], note="说明最初动机。")
    packs.add_memory(pack["id"], next_step["id"], note="本周先完成名单。")
    pack = packs.save(
        pack["id"],
        background="迁移目标是在不丢失资料的前提下完成切换。",
        decisions="先完成离线交接包，再邀请首批试点用户。",
        next_steps="周五前确定试点客户和联络人。",
    )
    packs.close()
    memories.close()

    # A new pair of stores proves both the editable project and its ordered references persist.
    reopened = ProjectPackStore(database)
    saved = reopened.get(pack["id"])
    assert saved is not None
    assert saved["description"] == "供新负责人快速了解迁移范围"
    assert saved["background"] == "迁移目标是在不丢失资料的前提下完成切换。"
    assert [item["memory_id"] for item in saved["items"]] == [
        decisions["id"], background["id"], next_step["id"]
    ]
    assert saved["items"][0]["note"] == "会上已达成一致。"

    archive = ZipFile(BytesIO(reopened.export_zip(saved["id"])))
    names = archive.namelist()
    assert names[0] == "项目资料总览.md"
    assert names[1:] == [
        "引用记忆/01-导出优先级.md",
        "引用记忆/02-项目由来.md",
        "引用记忆/03-试点待办.md",
    ]
    overview = archive.read("项目资料总览.md").decode("utf-8")
    assert "## 背景" in overview
    assert "## 已做决定" in overview
    assert "## 待处理事项" in overview
    assert "迁移目标是在不丢失资料的前提下完成切换。" in overview
    first_memory = archive.read(names[1]).decode("utf-8")
    assert "导出优先级" in first_memory
    assert "2026-10-12" in first_memory
    assert "https://example.org/meeting/export-priority" in first_memory
    assert "会上已达成一致。" in first_memory
    assert "团队决定先完成离线导出，再安排试点。" in first_memory

    # Editing a source memory marks its saved snapshot as stale without silently replacing it.
    changed_memory = MemoryStore(database)
    changed_memory.edit(decisions["id"], content="更新后的原始记忆正文。")
    updated = reopened.get(pack["id"])
    assert updated["items"][0]["changed"] is True
    assert updated["items"][0]["content"] == "团队决定先完成离线导出，再安排试点。"
    refreshed = reopened.refresh_reference(updated["items"][0]["id"])
    assert refreshed["content"] == "更新后的原始记忆正文。"

    assert reopened.remove_reference(updated["items"][1]["id"])
    remaining = reopened.get(pack["id"])
    assert [item["memory_id"] for item in remaining["items"]] == [
        decisions["id"], next_step["id"]
    ]
    assert changed_memory.get(background["id"])["content"] == (
        "星桥迁移用于把旧版服务迁至新的本地存储架构。"
    )
    archive.close()
    changed_memory.close()
    reopened.close()
