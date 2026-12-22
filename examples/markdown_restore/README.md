# Markdown 归档恢复示例

请从仓库根目录运行下面的示例。它会在临时目录中创建一个源 SQLite 数据库、一个新的目标 SQLite 数据库和一个 Markdown 归档，演示全量导出、首次恢复、重复恢复和恢复后的 JSON 搜索；脚本结束时会自动清理临时目录，不会改动默认记忆库。

```sh
(
  set -eu
  restore_dir="$(mktemp -d)"
  trap 'rm -rf "$restore_dir"' EXIT
  source_database="$restore_dir/source.sqlite3"
  target_database="$restore_dir/target.sqlite3"
  archive_path="$restore_dir/memory-archive.md"

  first_content="$(printf '%s\n\n%s' \
    '周六从南门集合，沿河岸步道走到旧码头。' \
    '出发前检查天气，并为儿童准备饮水。')"
  second_content="$(printf '%s\n\n%s' \
    '周日早晨给社区菜园的番茄和香草浇水。' \
    '南侧水龙头压力较低，建议分两轮完成。')"

  uv run memory-hub --db "$source_database" add "$first_content" \
    --title '周末河岸步道安排' \
    --tag 旅行 --tag 步道 \
    --source-url 'https://example.org/river-trail-plan' \
    --created-at 2026-12-20T09:00:00+00:00
  uv run memory-hub --db "$source_database" add "$second_content" \
    --title '社区菜园浇水记录' \
    --tag 社区 --tag 园艺 \
    --source-url 'https://example.org/community-garden' \
    --created-at 2026-12-21T09:00:00+00:00

  uv run memory-hub --db "$source_database" export \
    --format markdown --out "$archive_path"

  uv run memory-hub --db "$target_database" \
    import-markdown-archive "$archive_path"
  uv run memory-hub --db "$target_database" \
    import-markdown-archive "$archive_path"

  uv run memory-hub --db "$target_database" search '河岸步道' --json
  uv run memory-hub --db "$target_database" search '社区菜园' --json
)
```

第一次导入应显示新增 2 条、跳过 0 条；再次导入同一归档应显示新增 0 条、跳过 2 条。最后两条 `search --json` 命令分别检索恢复后的正文，并可核对标题、标签、记录时间和来源网址。目标库中的记忆编号可能与源库不同，因为归档 ID 不会被复用。
