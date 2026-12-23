# 按人物或项目只读审阅相似记忆

`duplicates list --entity` 只检查关联到指定人物或项目的记忆，并列出需要人工复核的候选组。人物和项目按完整名称匹配，忽略大小写及首尾空白。它不会写入审阅决定、合并、删除或更新记忆；相似度和“疑似冲突”等候选原因仅是核对线索，不代表已确定重复或存在语义矛盾。

以下示例使用独立临时数据库、虚构项目与人物，以及保留示例域名 `example.org`。先写入三条演示记录；只有这一步会创建数据库并添加记忆：

```sh
review_dir="$(mktemp -d)"
review_db="$review_dir/memories.sqlite3"

memory-hub --db "$review_db" add \
  "The Northstar migration currently targets 12 services with a 99.95% availability objective. The deployment window is Thursday." \
  --title "Northstar migration deployment plan" \
  --project "Northstar Migration" \
  --created-at "2025-06-01T09:15:00+00:00" \
  --source-url "https://example.org/northstar-plan-v1"

memory-hub --db "$review_db" add \
  "The Northstar migration currently targets 14 services with a 99.90% availability objective. The deployment window is Friday." \
  --title "Northstar migration deployment plan" \
  --project "Northstar Migration" \
  --created-at "2025-06-10T14:45:00+00:00" \
  --source-url "https://example.org/northstar-plan-v2"

memory-hub --db "$review_db" add \
  "The maple orchard irrigation controller uses a spare humidity sensor." \
  --title "Orchard irrigation sensor inventory" \
  --person "Taylor Morgan" \
  --created-at "2025-06-12T08:00:00+00:00" \
  --source-url "https://example.org/orchard-sensors"
```

## 有待人工复核的候选组

```sh
memory-hub --db "$review_db" duplicates list --entity "Northstar Migration" --threshold 0.48
```

实际输出：

```text
实体“Northstar Migration”的疑似重复/冲突组（需人工复核；相似度 0.82；阈值 0.48；候选原因（仅为疑似线索，非确定结论）：疑似冲突、需人工复核）：
记忆 #1
创建时间：2025-06-01T09:15:00+00:00
标题：Northstar migration deployment plan
正文：The Northstar migration currently targets 12 services with a 99.95% availability objective. The deployment window is Thursday.
来源网址：https://example.org/northstar-plan-v1

记忆 #2
创建时间：2025-06-10T14:45:00+00:00
标题：Northstar migration deployment plan
正文：The Northstar migration currently targets 14 services with a 99.90% availability objective. The deployment window is Friday.
来源网址：https://example.org/northstar-plan-v2
```

两条原文中的服务数量、可用性目标和部署日期不同，可能是计划更新，也可能需要纠正；须结合各自创建时间及来源人工判断，不能仅凭相似度或候选原因认定矛盾。

## 有关联记忆但没有候选组

```sh
memory-hub --db "$review_db" duplicates list --entity "Taylor Morgan" --threshold 0.48
```

实际输出：

```text
实体“Taylor Morgan”有 1 条关联记忆，但没有找到达到相似度阈值的疑似重复或冲突组。
```

## 没有关联记忆

```sh
memory-hub --db "$review_db" duplicates list --entity "Entity Not In Database" --threshold 0.48
```

实际输出：

```text
没有找到关联实体“Entity Not In Database”的记忆。
```

## JSON 与验证

`--threshold` 可省略，默认是 `0.48`。加 `--json` 时输出候选组数组，组内保留原记录的正文、创建时间及来源字段：

```sh
memory-hub --db "$review_db" duplicates list --entity "Northstar Migration" --json
```

上述两种无候选情况在 JSON 模式中都返回 `[]`；若需区分，请查看文本输出。示例用完后可自行删除 `$review_dir` 指向的临时目录，不影响正式数据库。

在仓库根目录安装依赖后，可运行：

```sh
python scripts/smoke_memory_review.py
```

该脚本通过真实 CLI 建立临时库，验证三种实体输出、JSON、原文与来源字段，并比较查询前后的数据库快照以确认查询只读。按输入文字查找相似记忆的独立示例见 `examples/similar_memory_review/`。
