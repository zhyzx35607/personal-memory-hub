# 按周回看记忆

以下示例使用虚构记录和独立 SQLite 数据库，不会写入默认记忆库。先在仓库根目录安装依赖：

```sh
uv sync --locked --group dev
```

写入一条周前记录、三条目标周记录和一条周后记录。每条记录都保留来源网址：

```sh
uv run memory-hub --db ./week-review-example.sqlite3 add "上周日整理了旅行清单。" --title "周前记录" --created-at 2026-12-20T23:30:00+08:00 --source-url https://example.test/travel-list
uv run memory-hub --db ./week-review-example.sqlite3 add "周一确认了周末出发时间。" --title "确认出发时间" --created-at 2026-12-21T09:15:00+08:00 --source-url https://example.test/trip-plan
uv run memory-hub --db ./week-review-example.sqlite3 add "周三订好了两晚住宿。" --title "预订住宿" --created-at 2026-12-23T14:20:00+08:00 --source-url https://example.test/hotel-booking
uv run memory-hub --db ./week-review-example.sqlite3 add "周日核对了返程车票。" --title "核对返程车票" --created-at 2026-12-27T18:40:00+08:00 --source-url https://example.test/return-ticket
uv run memory-hub --db ./week-review-example.sqlite3 add "下周一整理了票据。" --title "周后记录" --created-at 2026-12-28T09:00:00+08:00 --source-url https://example.test/receipts
```

指定 `2026-12-23` 所在自然周后，命令按上海时区展示周一至周日（`2026-12-21` 至 `2026-12-27`），按日列出原始正文与来源；周前和周后记录不会出现。第二条命令将同一回顾导出为 Markdown：

```sh
uv run memory-hub --db ./week-review-example.sqlite3 period-review --week 2026-12-23 --timezone Asia/Shanghai
uv run memory-hub --db ./week-review-example.sqlite3 period-review --week 2026-12-23 --timezone Asia/Shanghai --format markdown --out ./week-review-example.md
```

回顾只读取已有记录，不生成未经证实的总结，也不修改原始记录。运行真实安装入口的临时数据库冒烟验证可使用 `uv run python scripts/smoke_memory_week_review.py`。
