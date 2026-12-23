# 项目交接资料页示例

本示例为虚构人物 **Mira Sol** 和 **Lumen Atlas** 项目建立交接记忆档案。
两条记忆同时关联人物和项目，因此可以从任一资料页查看同一组内容。

## 添加记忆

在仓库根目录执行以下命令，并将数据库路径替换为你选择的位置：

```bash
memory-hub --db /tmp/lumen-atlas.sqlite3 --json add \
  "Mira 批准了 Lumen Atlas 的启动计划，并安排了第一个研究里程碑。" \
  --title "Lumen Atlas 启动计划" \
  --person "Mira Sol" \
  --project "Lumen Atlas" \
  --source-url "https://example.test/notes/lumen-kickoff" \
  --created-at "2026-01-15T09:00:00+00:00"

memory-hub --db /tmp/lumen-atlas.sqlite3 --json add \
  "Mira 整理了 Lumen Atlas 下一轮研究周期的交接检查清单。" \
  --title "Lumen Atlas 交接清单" \
  --person "Mira Sol" \
  --project "Lumen Atlas" \
  --source-file "lumen-atlas-handoff.md" \
  --created-at "2026-01-18T14:30:00+00:00"
```

第一条记忆使用 URL 来源，第二条使用虚构的文件来源。每个资料页还会暴露
`/records/1` 这样的内部记录链接，其中的数字就是 `add --json` 返回的记忆 ID。

## 查看资料页

分别查询虚构人物和项目：

```bash
memory-hub --db /tmp/lumen-atlas.sqlite3 profile \
  --name "Mira Sol" --kind person --json

memory-hub --db /tmp/lumen-atlas.sqlite3 profile \
  --name "Lumen Atlas" --kind project --json
```

两个 JSON 资料页都包含关联记忆、日期范围摘要、来源元数据，以及指向原始记录的
`/records/<id>` 链接。

## 运行冒烟检查

冒烟脚本会创建真实的临时 SQLite 数据库，通过真实 CLI 子进程插入两条记忆，重复
查询人物和项目资料页，检查 JSON 与 Markdown 导出，并验证所有只读资料页操作前后
数据库的原始字节和 SQL dump 均完全一致：

```bash
PYTHONPATH=src python scripts/smoke_memory_project_handoff.py
```

