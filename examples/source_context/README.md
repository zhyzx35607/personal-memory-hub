# 同源上下文数量上限

`source-context` 默认返回该来源的全部记录，按创建时间降序排列，时间相同时按记忆编号降序排列。使用 `--limit N` 可将结果数限制在 1 到 500 条。上限包含传入的记忆编号，剩余位置从其他同源记录中按创建时间降序、编号降序选取最新记录，最终列表仍按该顺序显示。HTTP API 的 `/api/memories/{id}/source-context` 接受相同的 `limit` 查询参数。

在仓库根目录运行以下示例。它在独立的临时 SQLite 数据库中写入三条虚构的步道通知，再用两条记录的上限查看同源上下文；脚本结束时会清理临时目录。

```sh
(
  set -e
  source_context_dir="$(mktemp -d)"
  trap 'rm -rf "$source_context_dir"' EXIT
  source_context_db="$source_context_dir/memory.db"

  uv run memory-hub --db "$source_context_db" add "步道通知：停车场入口在南侧。" \
    --source-url https://example.org/trail-notice --created-at 2026-12-07T08:00:00+08:00
  uv run memory-hub --db "$source_context_db" add "步道通知：东门开放时间为早上八点。" \
    --source-url https://example.org/trail-notice --created-at 2026-12-07T09:00:00+08:00
  uv run memory-hub --db "$source_context_db" add "步道通知：东门外新增一处饮水点。" \
    --source-url https://example.org/trail-notice --created-at 2026-12-07T10:00:00+08:00

  uv run memory-hub --db "$source_context_db" source-context 2 --limit 2
)
```

全新临时库中的编号为 `1`、`2`、`3`。查询编号 `2` 时，限量结果按 `3`、`2` 的顺序显示，并标记编号 `2` 为当前命中项。即使查询的是最早的编号 `1`，上限仍会保留该记录，并从其余同源记录中选择最新的一条填入剩余位置。

HTTP 服务使用同一个数据库时，可在搜索结果中取得记忆编号后传入该端点。例如服务位于本机 `8000` 端口时，编号 `2` 的请求如下：

```sh
curl 'http://127.0.0.1:8000/api/memories/2/source-context?limit=2'
```

省略 `--limit` 或 `limit` 会返回全部同源记录。两种接口都只接受 1 到 500 的限量值。
