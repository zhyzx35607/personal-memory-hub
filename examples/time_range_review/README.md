# 按日期范围回顾记忆

以下示例使用虚构记录和独立 SQLite 数据库，不会写入默认记忆库。在仓库根目录安装依赖：

```sh
uv sync --locked --group dev
```

先写入三条不同日期的记录，以及一条范围之外的记录：

```sh
uv run memory-hub --db ./time-range-example.sqlite3 add "整理了本月阅读清单。" --title "阅读清单" --created-at 2026-12-01T09:00:00+00:00
uv run memory-hub --db ./time-range-example.sqlite3 add "读完了第一本书并记下摘录。" --title "读书摘录" --created-at 2026-12-04T18:30:00+00:00
uv run memory-hub --db ./time-range-example.sqlite3 add "复盘本周的阅读进度。" --title "阅读复盘" --created-at 2026-12-07T20:00:00+00:00
uv run memory-hub --db ./time-range-example.sqlite3 add "这条记录不在回顾范围内。" --title "范围外记录" --created-at 2026-12-08T10:00:00+00:00
```

`--from` 和 `--to` 两端日期都包含在范围内。下面的命令会按记录日期回顾 2026-12-01 至 2026-12-07，并把完整结果写入 Markdown 文件；12 月 8 日的记录不会出现：

```sh
uv run memory-hub --db ./time-range-example.sqlite3 period-review --from 2026-12-01 --to 2026-12-07 --timezone UTC --format markdown --out ./time-range-review.md
```

也可以在同一个日期范围内追加关键词筛选。由于没有记录包含“完全不存在的词”，导出的 Markdown 会明确显示零条结果：

```sh
uv run memory-hub --db ./time-range-example.sqlite3 period-review "完全不存在的词" --from 2026-12-01 --to 2026-12-07 --timezone UTC --format markdown --out ./time-range-empty.md
```

`time-range-empty.md` 的内容如下：

```markdown
# 记忆周期回顾（按记录日期）

周期类型：自定义日期范围
日期范围：2026-12-01 至 2026-12-07
时区：UTC
关键词：完全不存在的词
共 0 条记忆

未找到匹配的记忆。
```

Markdown 文档保留记录日期和正文，便于按时间范围回顾；查询不会改写、删除或以模型生成的内容替换已有记忆。
