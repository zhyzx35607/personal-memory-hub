# 个人记忆库

这是一个本地优先的个人记忆库。它把笔记、收件箱条目和自己导出的 ChatGPT 对话保存在本机 SQLite 数据库中，并通过全文搜索、浏览器页面、命令行和 MCP 提供统一的回看入口。数据不会自动上传。

## 功能亮点

- 搜索笔记、收件箱和导入的对话，可按来源、标签、人物、项目和日期筛选；结果会显示关联人物，可直接打开人物页。可集中列出当前使用的标签，按项目或主题浏览相关记忆。
- 将暂时不需要的记忆归档而不删除；普通搜索默认隐藏已归档记录，可按状态查找并随时恢复。
- 从带来源信息的搜索命中查看同一来源的其他记忆，找回未命中关键词的上下文；无来源记录不会被合并到一起。
- 在首页快速保存一句话或网页链接，稍后在收集箱补标签、编辑内容并转为正式记忆。
- 上传语音备忘，在网页中校对转写稿后保存为记忆；详情页保留原音频回放，转写稿可搜索和按标签筛选。
- 将常用关键词、标签和日期筛选保存为智能集合，从侧栏快速打开；集合会重新搜索记忆，新加入的匹配内容会自动出现。
- 找出内容相近的记忆候选组，并查看原文和来源后逐组选择合并或保留。
- 在记忆之间建立带说明的关联，从任一条记忆双向浏览相关内容。
- 将重要记忆固定到单独列表，随时查看或取消固定；固定状态保存在当前 SQLite 数据库中。
- 从任意记忆打开关系图，查看已有的人物、标签和显式记忆关联，也可展开根据本地内容匹配的相关记忆推荐。
- 打开记忆详情时，根据标题、正文和标签在本地 SQLite 记录中查找相关旧记忆，并可隐藏当前不需要的推荐。
- 导入浏览器书签 HTML，按标题和文件夹找回收藏网页，添加备注并打开原网址。
- 预览并导入单个 Markdown 文件或目录中的本地笔记，逐文件报告导入结果；来源文件保存为文件名或相对于导入目录的路径。
- 将 `memory-hub export` 生成的 Markdown 记忆归档导入另一 SQLite 数据库，保留原有记忆并显示新增数量。
- 按周回看新增记忆、常用标签和关联人物，选择条目编写可编辑、可继续查看的周报；每条内容都能跳回原记忆。
- 按日期范围汇总新收藏的网页和笔记，按类型与标签筛选，并导出保留原始链接的 Markdown 周报。
- 从搜索结果选择多条记忆，逐条补充个人备注，并下载保留标题、标签和原始链接的 Markdown 知识包。
- 可按单条或多条编号导出 Markdown，也可按关键词、来源、标签和日期范围筛选后导出 Markdown、JSON 或 CSV；导出文件保留正文、来源、标签与时间，便于分享和检查，完整备份仍应保留 SQLite 数据库。
- 可按主题从本地记忆库导出 Markdown 或 JSON；导出保留匹配记忆的原文及记录字段，没有匹配项时不会生成或覆盖输出文件。
- 可将主题 JSON 记忆包迁移到另一数据库：先预览且不导入，再明确执行导入，并在目标库中搜索核对。
- 用 `memory-hub memory pack` 按关键词、标签、来源和到期日期筛选已有记忆，将条件保存为 JSON 供以后重用，并导出 Markdown 或 JSON；整个流程只读原记忆。
- 按主题关键词预览交接包候选，由用户明确选择记忆编号后生成 Markdown；保留所选记忆的原文、来源和时间，不按时间范围自动汇总。
- 按指定记忆编号生成 Markdown 上下文卡，集中整理选中记忆的正文、时间、标签和来源信息，便于携带或引用。
- 用可持续维护的项目资料包整理项目交接材料：用户手动编辑背景、已做决定和待处理事项，按顺序引用记忆并添加备注；引用保留来源和正文快照，可主动刷新并导出离线 Markdown ZIP，移除引用不会删除源记忆。
- 从搜索结果或标签、人物筛选结果中选择多条记忆，生成带原始记忆链接的主题摘要；可编辑摘要并保存，之后搜索、再次打开和继续修改。
- 将保存的网页和记忆加入待读清单，按状态整理并记录阅读进度和短评。
- 按年月日浏览时间线，按关联人物或标签缩小范围，并从记忆详情返回原来的时间线位置；也可浏览人物页、项目简报和原始记忆详情。
- 按日期回看当天保存的记忆，在当天条目中搜索；生成一周主题回顾，并从分组内容返回原始记忆详情。
- 按本地日期重新发现往年同一天或相邻七天内的记忆，按年份分组，支持指定回顾日期、标签筛选和返回原记忆详情。
- 在“今日回顾”中集中查看近期新增、尚未整理和抽取的旧记忆，可直接补标签与简短备注，并记录当天已回顾数量。
- 从记忆中选取一段内容，补上问题和答案，创建可回到来源的复习卡。
- 在“今日复习”中按来源记忆的标签筛选卡片，翻面作答并标记熟悉或稍后复习；可回到来源记忆查看上下文，无需模型。
- 导入自己导出的 ChatGPT 对话，并保留会话标识、消息角色、时间和分支信息。
- 在记忆详情中添加或移除人物关联，并从人物页按时间回看相关记忆；也可管理人物笔记、项目和可导出的 Markdown 上下文包。
- 附带的示例均为原创虚构内容，不含真实聊天记录。

新卡会在创建当天进入今日队列。复习卡采用固定间隔：选择“记住了”后，下次复习间隔依次为 1、3、7、14、30 天，此后每隔 30 天复习。选择“再看一次”会重置进度，并安排在次日再次出现。暂停的卡片不会进入到期队列。

## 快速开始

全新环境需要 Git 和 `uv`。项目支持 Python 3.10 及更高版本；`uv` 会为项目选择兼容的 Python。以下命令从源码目录运行。

Linux 或 macOS 可这样安装 `uv`：

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows PowerShell 可这样安装：

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

安装后重新打开终端，依次克隆项目、进入项目目录并安装锁定依赖。项目安装的 `memory-hub` 命令对应 `memory_hub.cli:main`；也可用 `uv run python -m memory_hub` 调用同一 CLI。下面的命令会使用独立的示例数据库完成首次保存、检索和 Markdown 导出：

```sh
git clone https://github.com/zhyzx35607/personal-memory-hub.git
cd personal-memory-hub
uv sync --locked --group dev
uv run memory-hub --help
uv run memory-hub --db ./quickstart.sqlite3 add "发布后检查备份任务是否完成" --title "备份检查" --tag 快速开始
uv run memory-hub --db ./quickstart.sqlite3 search "备份任务" --tag 快速开始
uv run memory-hub --db ./quickstart.sqlite3 export --tag 快速开始 --format markdown --out ./quickstart-export.md
```

上述命令都使用项目目录下的 `quickstart.sqlite3`，不会写入默认个人数据库；`--format markdown` 生成的文件为 `quickstart-export.md`。同一数据库会在下次运行时继续使用；读写命令和 `serve` 需指向同一数据库，相对路径以运行命令时的当前目录为准。省略 `--db` 时优先使用 `MEMORY_HUB_DB` 指定的路径，否则使用默认路径。导出命令也可以省略 `--format markdown`，因为 Markdown 是默认格式。启动浏览器页面并打开这份示例数据：

```sh
uv run memory-hub serve --db ./quickstart.sqlite3
```

等终端显示服务地址后，在浏览器打开 `http://127.0.0.1:8000`。服务会持续占用当前终端；按 `Ctrl+C` 可正常停止。

### 周期回顾快速入口

安装好 Git、`uv` 和 Python 3.10+ 后，在仓库根目录执行 `uv sync --locked --group dev`，即可使用命令行回看已经保存的内容。周期回顾只读取本地 SQLite，不改写原记忆，也不会调用模型生成摘要；每条结果会保留记录编号、日期、原文、标签和来源（来源网址、文件或对话，没有来源时会明确标注）。

使用 `period-review` 按自然周或自选日期范围回顾。`--week` 可填写目标周内任意日期，周期按周一至周日计算；省略 `--week` 和日期范围时使用上一完整自然周。例如 `2026-12-16` 所在周是 `2026-12-14` 至 `2026-12-20`：

```sh
uv run memory-hub period-review --week 2026-12-16 --timezone Asia/Shanghai
uv run memory-hub period-review --week 2026-12-16 --timezone Asia/Shanghai --format markdown --out ./weekly-review.md
```

自选日期范围使用 `--from` 和 `--to`，两端日期均包含在内，也可组合关键词、标签和来源筛选。默认按日期分组显示完整正文与来源；`--format markdown` 可输出便于回顾的 Markdown，`--out` 路径可选（省略时显示在终端），`--format json` 可输出结构化结果：

```sh
uv run memory-hub period-review --from 2026-12-01 --to 2026-12-07 --format markdown
uv run memory-hub period-review --from 2026-12-01 --to 2026-12-07 \
  --format markdown --out ./period-review.md
```

周期回顾只读已有 SQLite 数据，不会改写或删除记录；没有匹配项时，终端和 Markdown 会显示“未找到匹配的记忆。”，JSON 则返回 `count: 0` 和空的 `groups` 数组。Markdown 保留记录正文及日期，不调用模型改写内容。若数据库尚不存在或结构需要升级，命令会提示原因；请先运行其他常规记忆命令完成初始化或升级。日期范围示例见 [`examples/time_range_review/README.md`](examples/time_range_review/README.md)，也可运行以下脚本用临时数据库验证真实 CLI 的范围筛选与记录不变：

```sh
uv run python scripts/smoke_memory_time_range_review.py
```

从合成记录开始的可复制示例见 [`examples/week_review/README.md`](examples/week_review/README.md)。下面的冒烟脚本使用临时 SQLite 数据库，通过安装后的 `memory-hub` 命令真实写入跨周记忆、回看并导出，核对日期、正文、来源、相邻周排除和记录不变：

```sh
uv run python scripts/smoke_memory_week_review.py
```

### 一键验证 Markdown 导出

安装开发依赖后，可以用一条命令在临时 SQLite 数据库中验证 Markdown 导出。脚本会创建 504 条记忆，其中 502 条带有 `archive` 标签、2 条没有标签；它会检查全量导出、单标签导出、标签与日期组合筛选、空结果文件，以及导出前后的 SQLite 记录是否一致。全量导出和单标签导出都超过 500 条。脚本结束后会自动清理临时数据：

```sh
uv run python scripts/smoke_memory_markdown_export.py
```

一次实跑的结果节选如下。临时文件路径会随每次运行变化：

```text
$ uv run python scripts/smoke_memory_markdown_export.py
已导出 504 条记忆到：…/exports/full/all.md
Unfiltered Markdown: verified 504 records
已导出 502 条记忆到：…/exports/tagged.md
Single-tag Markdown: verified 502 records
已导出 109 条记忆到：…/exports/tagged-date.md
Tag/date Markdown: verified 109 records from 2024-06-10 through 2024-06-15
Empty Markdown export: verified
SQLite record snapshot: unchanged
```

结果确认 Markdown 正文、标签、记录时间和来源网址均保留；日期范围包含 2024-06-10 与 2024-06-15 两端。空筛选会生成含“未找到符合条件的记忆。”的 Markdown 文件，导出过程不会改动 SQLite 中的记忆记录。

#### 手动演练：中文样例与组合筛选

下面的演练只使用临时 SQLite 数据库和虚构的中文内容，不会读取或修改默认个人数据库。三条样例分别覆盖标签、来源网址、记录时间和正文；第二条会被日期范围排除，第三条会被标签排除：

```sh
(
  set -eu
  demo_dir="$(mktemp -d "${TMPDIR:-/tmp}/memory-export-demo.XXXXXX")"
  trap 'rm -rf "$demo_dir"' EXIT
  db="$demo_dir/memories.sqlite3"
  before_db="$demo_dir/memories-before-export.sqlite3"
  all_md="$demo_dir/all.md"
  selected_md="$demo_dir/research-june.md"
  empty_md="$demo_dir/empty.md"

  uv run memory-hub --db "$db" add \
    "记录河岸步道的春季开放时间，出发前确认北门是否开放。" \
    --title "河岸步道开放时间" --tag "研究" --tag "出行" \
    --source-url "https://example.com/river-walk" \
    --created-at "2026-06-12T09:00:00+00:00"
  uv run memory-hub --db "$db" add \
    "整理秋季步道安排，建议避开周末人流高峰。" \
    --title "秋季步道安排" --tag "研究" \
    --source-url "https://example.com/river-walk/autumn" \
    --created-at "2026-09-12T09:00:00+00:00"
  uv run memory-hub --db "$db" add \
    "周末采购清单：带上可重复使用的购物袋。" \
    --title "周末采购清单" --tag "生活" \
    --source-url "https://example.com/shopping" \
    --created-at "2026-06-15T10:30:00+00:00"

  cp "$db" "$before_db"
  uv run memory-hub --db "$db" export \
    --format markdown --out "$all_md"
  uv run memory-hub --db "$db" export \
    --tag "研究" --after 2026-06-01 --before 2026-06-30 \
    --format markdown --out "$selected_md"
  uv run memory-hub --db "$db" export \
    --tag "不存在的标签" --format markdown --out "$empty_md"

  all_count="$(grep -c '^## ' "$all_md")"
  selected_count="$(grep -c '^## ' "$selected_md")"
  test "$all_count" -eq 3
  test "$selected_count" -eq 1
  grep -Fq '河岸步道开放时间' "$selected_md"
  if grep -Fq '秋季步道安排' "$selected_md" || grep -Fq '周末采购清单' "$selected_md"; then
    printf '筛选结果包含了不应出现的记忆。\n' >&2
    exit 1
  fi
  cmp "$before_db" "$db"

  printf '\n--- 导出数量（全量 3 条，筛选 1 条）---\n'
  printf '全量：%s\n筛选：%s\n' "$all_count" "$selected_count"
  printf '\n--- 日期和标签筛选结果（应只有 1 条）---\n'
  sed -n '1,80p' "$selected_md"
  printf '\n--- 空结果提示 ---\n'
  grep -nF '未找到符合条件的记忆。' "$empty_md"
)
```

脚本会断言全量文件包含 3 条记忆，`research-june.md` 只包含“河岸步道开放时间”这 1 条，并用 `cmp` 确认导出前后的 SQLite 字节内容未变；筛选结果中应能看到标题、完整正文、`研究`/`出行` 标签、来源网址和记录时间。Markdown 文件原文会对特殊字符加反斜杠，例如来源网址显示为 `https://example\.com/river\-walk`，记录时间显示为 `2026\-06\-12T09:00:00\+00:00`；渲染 Markdown 后会显示为正常的网址和时间。`empty.md` 应包含“未找到符合条件的记忆。”。这里没有加 `--confirm`，因为演练需要自动写出空结果文件；有匹配结果时加 `--confirm` 会先预览记录并等待输入 `y` 或“是”后写入文件，而空结果即使加了 `--confirm` 也只会提示未找到结果、不创建导出文件。

除了上面的可读演练，还可以运行另一个隔离检查，验证关键词、标签、日期和来源的组合筛选及空结果：

```sh
uv run python scripts/smoke_export_selected_memories.py
```

只想快速生成自己的 Markdown 文件时，可复制下面的命令。它会新增一条带标签的记忆并将匹配内容写入 `quickstart-export.md`：

```sh
uv run memory-hub --db ./quickstart.sqlite3 add "记录一次 Markdown 导出" --title "导出示例" --tag 导出
uv run memory-hub --db ./quickstart.sqlite3 export --tag 导出 --format markdown --out ./quickstart-export.md
```

### 使用临时 SQLite 数据库验证

安装依赖后，可运行以下检查，验证真实 CLI、Web 服务和 MCP 的基本读写流程：

```sh
uv run python scripts/smoke_ci_memory_recovery.py
uv run python scripts/smoke_memory_ci_recovery.py
uv run python scripts/smoke_memory_recovery.py
uv run python scripts/smoke-memory-export.py
uv run python scripts/smoke_memory_correction.py
uv run python scripts/smoke_source_context.py
python scripts/smoke_memory_search.py
python scripts/smoke_memory_filtered_search.py
python scripts/smoke_memory_tagged_organization.py
python scripts/smoke_memory_tag_filter.py
python scripts/smoke_memory_tag_groups.py
python scripts/smoke_markdown_note_import.py
python scripts/smoke_memory_expiry.py
```

`smoke_ci_memory_recovery.py` 会新建临时 SQLite 数据库，通过真实的本机 Web/API 服务写入中文记忆、按关键词搜索并读取完整正文，停止并重新启动服务进程后再次核对正文；成功时仅输出脱敏的通过信息，不打印记忆正文。

`smoke_memory_ci_recovery.py` 已纳入 CI 必跑门禁，进一步通过收件箱 API 保存原创中文正文、来源标记和来源网址，再整理为正式记忆；通过 `python -m memory_hub` 详情命令和真实 MCP 标准输入输出客户端交叉核对正文及来源网址。脚本还会按关键词搜索并读取详情，重启同一数据库的服务后确认搜索仍命中原记录，再核对记忆详情的正文与来源网址，以及原始收件箱条目的正文、来源标记和网址；成功时仅输出脱敏的通过信息，不打印记忆正文。

历史 CI #342 曾在 `uv run ruff check .` 步骤因测试文件漏导入 `ProjectStore` 和未使用的 `unlinked_memory` 赋值而失败；两处均已按根因修复，没有放宽 Ruff 规则。失败运行编号、对应提交、首个诊断及验证记录见 [2026-12-27 验收记录](docs/records/2026-12-27-Ruff红灯与记忆恢复验收.md)。

`smoke_memory_recovery.py` 还验证筛选后 JSON 导出；`smoke-memory-export.py` 验证 Markdown 和 JSON 导出。以上四个脚本结束时都会自动清理临时数据，不修改 `quickstart.sqlite3` 或默认个人数据库，也不需要安装浏览器。

`smoke_memory_correction.py` 使用隔离的临时 SQLite 数据库，通过真实 CLI 验证按编号更正、默认搜索只显示当前事实、旧正文仍可通过历史查询查看，以及无关记忆保持不变。脚本仅输出通过信息，不打印记忆正文。

`smoke_source_context.py` 通过真实 CLI 和本机 HTTP API，在两个独立的临时 SQLite 数据库中写入分散笔记、执行关键词搜索，再按返回编号展开同源记录；它会检查未命中关键词的同源正文、异源与跨库隔离、无来源提示、详情入口，以及展开前后数据库记录不变。脚本结束后会清理临时数据库。

`smoke_memory_search.py` 使用隔离的临时 SQLite 数据库，通过真实 CLI 验证关键词与多个标签组合筛选、正文/标签/时间展示、无结果提示，以及检索前后记忆记录不变；脚本结束时自动清理临时数据。

`smoke_memory_filtered_search.py` 使用临时 SQLite 数据验证真实 CLI 按标签和起止日期组合筛选记忆；脚本结束时自动清理数据。

`smoke_memory_tagged_organization.py` 使用临时 SQLite 数据验证真实 CLI 和 HTTP API 的标签添加、多个标签同时筛选、匹配记忆及标签展示、无匹配提示和移除标签后的结果；结束时自动停止服务并清理数据。

`smoke_markdown_note_import.py` 通过真实 CLI 验证单文件和递归目录导入、中文一级标题、无一级标题时使用文件名、空目录和无法按 UTF-8 读取的文件；核对预览不写入记忆、部分失败逐文件报告、新增编号及全新查询进程中的持久化正文。只使用临时 SQLite 数据库并自动清理，不接触已有记忆库，也无需模型服务或外部网络。

`smoke_memory_expiry.py` 通过真实 CLI 和隔离的临时 SQLite 数据库验证添加到期日期、普通查询展示到期状态、即将到期与已过期筛选、清除到期日期，以及逐条确认后删除已过期记忆；脚本结束时自动清理数据。

`smoke_memory_tag_filter.py` 通过真实 CLI 和临时 SQLite 数据库验证新建记忆、追加与移除标签、按标签筛选、从查询结果打开完整详情，以及升级前无标签旧记录的读取与补标签；脚本结束时自动清理数据库。

`smoke_memory_tag_groups.py` 通过真实 CLI 和临时 SQLite 数据库验证标签增删、按标签查看记忆正文与标签、列出当前使用的标签，以及跨进程持久化；脚本结束时自动清理数据库。

也可以将命令行安装为全局工具：

```sh
uv tool install git+https://github.com/zhyzx35607/personal-memory-hub.git
memory-hub --help
```

在安装了该项目的 Python 环境中，也可运行正式模块入口 `python -m memory_hub --help`；`python -m personal_memory_hub --help` 保留为兼容入口，两者调用同一 CLI。

在源码目录中安装开发依赖并运行交互示例：

```sh
uv sync --locked --group dev
uv run memory-hub demo
```

该交互示例依次演示保存、搜索、更正和删除记忆，使用独立的临时 SQLite 数据库，并在结束时自动清理。也可以直接启动浏览器页面：

```sh
memory-hub serve
```

默认地址为 `http://127.0.0.1:8000`。

## 常见问题与恢复

- **提示找不到 `uv` 或 `git`：** 确认安装成功后重新打开终端，再运行 `uv --version` 或 `git --version` 检查命令是否可用。
- **依赖安装失败：** 确认当前目录是仓库根目录且网络可用，然后重试 `uv sync --locked --group dev`。首次安装需要下载项目依赖。
- **Ruff 检查失败或 CLI 入口异常：** 在仓库根目录先运行 `uv sync --locked --group dev`，再分别检查 `uv run ruff check .`、`uv run memory-hub --help` 和 `uv run python -m memory_hub --help`。若 Ruff 仍报告问题，先保留并处理首个诊断；不要添加 `noqa` 或扩大忽略范围来掩盖错误。历史 CI #342 的诊断和修复记录见上方验收文档。
- **提示端口已被占用：** 换用其他端口启动，并打开对应地址：

  ```sh
  uv run memory-hub serve --db ./quickstart.sqlite3 --port 8001
  ```

  然后访问 `http://127.0.0.1:8001`。保持运行服务的终端窗口打开；关闭服务后页面将无法连接。
- **网页或命令行看不到刚保存的记录：** 检查读写命令和 `serve` 是否都指向同一个数据库。使用 `--db PATH` 时，确认相对路径所处的当前目录一致，或使用同一绝对路径；省略 `--db` 时优先使用 `MEMORY_HUB_DB` 指定的路径，否则使用默认路径。快速开始示例使用 `quickstart.sqlite3`，与默认个人数据库相互独立。
- **需要恢复数据或怀疑数据库异常：** 先按 `Ctrl+C` 停止服务，确认实际使用的数据库路径（命令中的 `--db`、`MEMORY_HUB_DB`，或默认路径），并复制原 SQLite 文件及其旁边的 `voice-audio/` 目录；不要为了排错删除或覆盖原库。若有可用的便携 JSON/JSONL 备份，先预览并确认，再恢复到新数据库，最后启动服务使用新库。例如：

  ```sh
  uv run memory-hub --db ./recovered.sqlite3 backup preview ./memory-backup.jsonl
  uv run memory-hub --db ./recovered.sqlite3 backup restore ./memory-backup.jsonl --duplicates skip --conflicts skip
  uv run memory-hub serve --db ./recovered.sqlite3
  ```

  `backup preview` 不会导入记忆记录，但可能创建或初始化指定的目标数据库；恢复命令会写入该目标库，不会替换原 SQLite 文件。便携备份只迁移记忆记录，不含独立知识关联、未整理收件箱条目或语音附件；`voice-audio/` 需单独保留。完整备份和恢复边界见“可移植备份与恢复”。

## 基本使用

```sh
memory-hub add "暂存环境发布窗口是周二 10 点" --tag 工作
memory-hub search "发布窗口"
memory-hub search --tag 工作
memory-hub show <记录编号>
memory-hub edit <记录编号> "暂存环境发布窗口改为周二 11 点"
memory-hub delete <记录编号>
```

搜索关键词可与 `--source`、`--tag`、`--person`、`--project`、`--after YYYY-MM-DD`、`--before YYYY-MM-DD`、`--timeline` 和 `--archive-status active|archived|all` 组合使用；来源会匹配来源网址、文件名、会话标识或会话分支，起止日期均包含在内。普通搜索默认只显示未归档记忆；需要查看归档记录时，可指定 `--archive-status archived`，查看全部记录时指定 `--archive-status all`。加上 `--json` 可输出 JSON。通过 `--db PATH` 或 `MEMORY_HUB_DB` 环境变量可以选择数据库。默认数据库位于 `${XDG_DATA_HOME:-$HOME/.local/share}/memory-hub/memory.db`。

已有记忆可追加标签，或只移除指定标签；这不会更改记忆正文或其他标签：

```sh
memory-hub tag add <记录编号> 工作 发布
memory-hub tag remove <记录编号> 发布
memory-hub tag list
```

`tag list` 只列出仍关联至少一条记忆的标签。按标签查看记忆时，命令行搜索结果会显示完整正文、记录时间和标签；加上 `--json` 可取得结构化记录结果。搜索默认最多返回 20 条，可用 `--limit` 调整：

```sh
memory-hub search --tag 工作
memory-hub search --tag 工作 --json
```

旧版 SQLite 数据库中的记忆无需预先迁移即可读取，查询结果会显示“标签：无”；之后可直接用 `tag add` 为其补充标签。

也可通过 API 管理标签：`POST /api/records/{id}/tags` 追加，`DELETE /api/records/{id}/tags` 移除，请求 JSON 使用 `tags` 数组，例如：

```sh
curl -X POST 'http://127.0.0.1:8000/api/records/123/tags' \
  -H 'Content-Type: application/json' -d '{"tags":["工作","发布"]}'
curl -X DELETE 'http://127.0.0.1:8000/api/records/123/tags' \
  -H 'Content-Type: application/json' -d '{"tags":["发布"]}'
```

### 命令行关键词搜索

搜索词会在记忆标题、正文和标签中查找。每条命令行结果会直接显示记录编号、记录时间、标签和完整正文，并列出命中词；也可用 `memory-hub show <记录编号>` 查看该记录详情。省略关键词时，也可只按标签筛选。关键词可与来源、一个或多个标签及记录日期范围组合筛选；重复传入 `--tag` 时，结果须同时包含所有指定标签。`--after` 和 `--before` 分别指定记录日期的起始和结束边界，二者均包含在结果中。普通搜索只返回未归档记录；可用 `--archive-status active|archived|all` 选择只看未归档、只看已归档或查看全部记录。无匹配时，未指定标签会提示“没有找到符合当前搜索条件的记忆。”，指定标签时会提示“没有找到符合所选标签及其他搜索条件的记忆。”。检索本身不会新增、修改或删除记忆记录；首次打开需要迁移的旧数据库时，CLI 初始化仍可能更新数据库结构或迁移旧字段。运行 `python scripts/smoke_memory_filtered_search.py` 可验证 CLI 的标签与日期组合筛选；运行 `python scripts/smoke_memory_search.py` 可验证真实 CLI 的关键词与多个标签组合搜索、正文/标签/时间展示、无匹配提示及检索前后记录不变。例如：

```sh
memory-hub search "发布窗口"
memory-hub search --tag 工作
memory-hub search "发布窗口" --tag 工作 --after 2026-06-01 --before 2026-06-30
memory-hub search "发布窗口" --tag 工作 --tag 发布 --after 2026-06-01 --before 2026-06-30
memory-hub search "发布窗口" --source example.com --after 2026-06-01 --before 2026-06-30
memory-hub search "发布窗口" --tag 工作 --tag 发布
curl --get 'http://127.0.0.1:8000/api/search' \
  --data-urlencode 'q=发布窗口' --data-urlencode 'tag=工作' \
  --data-urlencode 'after=2026-06-01' --data-urlencode 'before=2026-06-30'
curl --get 'http://127.0.0.1:8000/api/search' \
  --data-urlencode 'q=发布窗口' --data-urlencode 'source=example.com' \
  --data-urlencode 'after=2026-06-01' --data-urlencode 'before=2026-06-30'
curl --get 'http://127.0.0.1:8000/api/search' \
  --data-urlencode 'q=发布窗口' --data-urlencode 'tag=工作' --data-urlencode 'tag=发布'
```

API 查询需先运行 `memory-hub serve`；成功时返回包含 `query` 和 `results` 的 JSON。

### 归档与恢复记忆

归档只是将记录标记为已归档，不会删除正文、标签、来源或其他记录信息。常规 `search` 默认隐藏已归档记忆；使用 `--archive-status archived` 可查找归档内容，`active` 仅看未归档内容，`all` 则两者都看。`archive` 可按关键词、标签和包含首尾日期的范围批量归档，`archived` 可按相同筛选条件列出归档记录并用 `--limit` 限制数量；结果会显示记录编号，方便后续恢复。命令支持普通文本结果和 `--json` 结构化结果。`restore` 按一个或多个编号恢复记录，恢复后它们会重新出现在默认搜索结果中：

```sh
memory-hub archive --keyword "旧版临时方案" --tag 已完成 --after 2026-01-01 --before 2026-03-31
memory-hub archived --keyword "旧版临时方案" --limit 20
memory-hub search "旧版临时方案" --archive-status archived --json
memory-hub restore 123 124
memory-hub search "旧版临时方案"
```

归档至少需要一个有效筛选条件，防止误归档全部记忆；关键词、标签和日期条件同时生效，重复指定 `--tag` 时必须同时匹配所有标签。日期须采用 `YYYY-MM-DD` 格式，起始日期不能晚于结束日期。归档与恢复均会显示实际受影响数量；没有匹配结果或重复操作时显示 0 条并说明原因。`restore` 可一次恢复多个编号，同一编号不会重复计数。`archived --limit` 的有效范围为 1–500，默认返回 100 条。常规 Markdown 导出也会隐藏归档记忆，恢复后可再次导出。

可用 `--json` 输出机器可读结果，例如 `memory-hub archive --keyword "旧版临时方案" --json`。若要在不触碰默认个人数据库的情况下试用，可让每条命令都使用相同的 `--db PATH`；不同路径对应彼此隔离的 SQLite 数据库：

```sh
memory-hub --db ./archive-demo.sqlite3 add "已完成的迁移方案，仅用于归档示例" --tag 已完成
memory-hub --db ./archive-demo.sqlite3 archive --keyword "已完成的迁移方案"
memory-hub --db ./archive-demo.sqlite3 archived --limit 10
memory-hub --db ./archive-demo.sqlite3 restore 1
```

省略 `--db` 时会使用默认数据库；归档、查看和恢复命令必须指向同一个 SQLite 文件，才能操作同一批记录。

运行 `python scripts/smoke_memory_archive.py` 可在临时 SQLite 数据库中实跑完整 CLI 流程，核对批量归档、搜索隐藏、归档检索、恢复及原始数据保留。

### 按筛选条件生成记忆包

`memory-hub memory pack` 可按关键词、标签、来源、到期日期范围和结果数量筛选已有记忆。默认在终端生成可复制的 Markdown 上下文预览，每条结果保留记忆编号和来源信息；也可将结果保存为 Markdown 或 JSON。下面的命令导出 Markdown 并保存筛选条件，之后可载入同一条件导出 JSON：

```sh
memory-hub memory pack --keyword "发布窗口" --tag 工作 --source example.com \
  --expires-from 2026-12-01 --expires-to 2027-01-31 --limit 20 \
  --save-config ./memory-pack-filters.json --out ./memory-pack.md
memory-hub memory pack --load-config ./memory-pack-filters.json \
  --format json --out ./memory-pack.json
```

筛选配置 JSON 包含 `keyword`、`tag`、`source`、`expires_from`、`expires_to` 和 `limit` 字段，例如：

```json
{
  "keyword": "发布窗口",
  "tag": "工作",
  "source": "example.com",
  "expires_from": "2026-12-01",
  "expires_to": "2027-01-31",
  "limit": 20
}
```

可用 `--load-config PATH` 载入条件，显式提供的筛选参数会覆盖配置中的对应值；`--save-config PATH` 保存本次条件。`--format markdown|json` 选择导出格式，`--out PATH` 写入文件，省略时输出到标准输出。`--source` 是可选筛选条件；省略时不按来源限制结果。也可使用 `memory-hub pack` 简写。

启动 `memory-hub serve` 后，`GET /api/memory-pack` 可用相同条件返回 Markdown 或 JSON。CLI 与 API 的精确参数分别是 `--keyword` / `keyword`（API 也接受 `q`）、`--tag` / `tag`、`--source` / `source`、`--expires-from` / `expires_from`、`--expires-to` / `expires_to`、`--limit` / `limit` 和 `--format` / `format`；来源参数可以省略。以下示例省略来源筛选：

```sh
memory-hub memory pack --keyword "发布窗口" --tag 工作 --format markdown
curl --get 'http://127.0.0.1:8000/api/memory-pack' \
  --data-urlencode 'keyword=发布窗口' --data-urlencode 'tag=工作' \
  --data-urlencode 'format=markdown'
```

没有匹配项时，CLI 的 Markdown 会显示“没有找到符合条件的记忆。”；JSON 输出仍是有效空数组 `[]`，CLI 同时在标准错误中提示。API 返回 HTTP 200，Markdown 正文包含相同提示，JSON 正文为 `[]`。例如：

```sh
memory-hub memory pack --keyword "不存在的测试关键词" --format markdown
curl --get 'http://127.0.0.1:8000/api/memory-pack' \
  --data-urlencode 'keyword=不存在的测试关键词' --data-urlencode 'format=json'
```

可以运行 `python scripts/smoke_context_pack.py`，使用临时 SQLite 数据库通过真实 CLI 验证关键词检索、终端预览、Markdown 文件导出及无匹配提示；脚本结束后会自动清理临时数据。

筛选和导出只读取已有记忆，不会新增、编辑或删除记录。筛选文件只保存条件，不是记忆快照；每次载入都会根据当前数据库重新匹配。Markdown 和 JSON 文件仅包含匹配结果，不是完整备份；便携备份可迁移记忆记录，但不包含独立知识关联、未整理收件箱条目或语音附件。需要完整迁移时，请同时备份 SQLite 数据库及 `voice-audio/` 目录。分享导出文件前，请检查其中是否包含不宜公开的内容。

### 按主题生成上下文交接包

`topic-pack` 按主题关键词列出候选记忆供预览，并标明匹配片段只是检索摘录而非摘要；确认后用可重复的 `--id` 明确选择要交接的记录，再用 `--out` 将所选内容写入 Markdown。文件保留每条记忆的原文、来源和记录时间，不生成摘要。与按日期范围组织的周期回顾不同，主题交接包由主题驱动，且包含哪些记忆由你选择：

```sh
memory-hub topic-pack "发布窗口"
memory-hub topic-pack "发布窗口" --id 12 --id 18 --out ./发布窗口交接.md
```

### 临时记忆到期管理

可以为有时效的记忆设置到期日期，日期格式为 `YYYY-MM-DD`。新增时传入 `--expires-on`，之后可用 `edit` 修改日期，或清除到期日期。以下示例把数据库放在独立临时目录中，退出 shell 时自动清理，不会改动默认个人记忆库：

```sh
expiry_dir="$(mktemp -d)"
trap 'rm -rf "$expiry_dir"' EXIT
expiry_db="$expiry_dir/memory.sqlite3"
record_id="$(memory-hub --db "$expiry_db" add "临时测试事项：检查会议室投影仪" --expires-on 2027-01-05 --json | python -c 'import json, sys; print(json.load(sys.stdin)["id"])')"
memory-hub --db "$expiry_db" edit "$record_id" --expires-on 2027-01-15
memory-hub --db "$expiry_db" expiry list --status upcoming --within 30
memory-hub --db "$expiry_db" edit "$record_id" --clear-expires-on
```

普通 `show` 和 `search` 结果会显示到期状态及日期：已过期、今日到期、即将到期（未来 30 天内）或未到期。用 `expiry list` 查看即将到期或已经过期的记忆；`--within` 指定即将到期的天数，`--from` 和 `--to` 可按到期日期范围筛选。加上 `--json` 可输出 JSON，并保留 `expires_on` 日期字段：

```sh
memory-hub expiry list --status upcoming --within 30
memory-hub expiry list --status expired
memory-hub expiry list --status expired --from 2026-01-01 --to 2026-12-31 --json
```

运行 `memory-hub expiry review` 可集中复核未来 30 天内到期的记忆。复核会逐条展示完整详情和正文，并要求对当前条目单独选择；不会把整批记录自动保留或删除。可用 `--within` 调整天数、用 `--from` 和 `--to` 按到期日期范围筛选，或用 `--status all`、`--status expired` 复核其他到期记录：

```sh
memory-hub expiry review
memory-hub expiry review --status all --from 2026-12-16 --to 2027-01-15
```

选择保留会清除该条记忆的到期日期，但保留其正文及其他信息；也可继续用 `memory-hub edit <记录编号> --clear-expires-on` 手动清除日期。选择 `d`（删除）或输入“删除”就是对当前这条记忆的明确确认，之后会立即永久删除且无法撤销。到期只用于标记和筛选记忆，不会自动删除数据；即使记忆已过期，仍可照常查询、查看和编辑。

### 记忆复核队列

运行 `memory-hub review-queue` 可逐条整理待确认记忆。命令会针对当前记忆询问保留或移除；每次选择只应用于这一条，不会自动批量保留或移除。选择删除会立即永久删除该记忆且无法撤销；保留则会标记为已复核。队列为空时会提示没有待整理的记忆并正常结束，不会更改数据。可运行 `python scripts/smoke_memory_review_queue.py` 验证逐条确认和空队列处理。

### 固定、取消固定与查看固定列表

固定记忆后，可通过 `pinned` 单独查看固定列表；取消固定只会移除固定状态，不会删除或修改记忆正文、标签或来源。先从新增或搜索结果中找到记忆编号，再执行：

```sh
memory-hub pin <记忆编号>
memory-hub pinned
memory-hub unpin <记忆编号>
memory-hub pinned
```

例如，若搜索结果中的编号为 `12`，可运行 `memory-hub pin 12` 固定，再用 `memory-hub pinned` 查看；之后运行 `memory-hub unpin 12` 取消固定。固定状态属于当前数据库，所有命令都应使用相同的默认数据库，或传入相同的 `--db PATH` / 设置 `MEMORY_HUB_DB`。此处的全局固定列表独立于人物或项目档案；`profile --pin` 用于固定某个档案下的关联记忆，不会将记忆加入全局固定列表。

### 在搜索结果中查看长记忆正文

长正文的命令行搜索结果会直接显示完整正文，方便阅读和复制；也可以把结果中的记忆编号传给 `show` 单独查看记录详情。下面使用临时数据库保存并检索一条虚构的设备维护记录，不会改动个人数据库：

```sh
search_dir="$(mktemp -d)"
trap 'rm -rf "$search_dir"' EXIT
search_db="$search_dir/memory.db"
long_text=$(cat <<'EOF'
气象站维护记录：例行巡检先检查外壳、支架和传感器是否松动，再清理通风口附近的落叶。确认电源指示正常后，记录室内温湿度，并与站点屏幕上的读数对照。若数值偏差较大，先拍照记录当前状态，不要立即重置设备。

网络检查时，依次确认路由器供电、网线连接和本地状态页是否可访问。短暂断网后先等待设备自动重连；如果状态页仍不可访问，记录发生时间和指示灯状态，再检查备用网络。恢复连接后核对数据时间戳，避免把补传数据误认为实时读数。

每月进行一次断电恢复演练：保存当前配置，断开主电源，等待设备完全停止后再重新供电。重启完成后执行离线校验，逐项检查传感器读数、时钟、网络状态和最近一条数据记录。若校验未通过，保留日志和配置副本，暂停发布数据，待查明原因后再恢复运行。

巡检结束时整理照片、读数和异常日志，按日期归档；只在复核记录完整后关闭维护事项。更换零件时写明型号和更换日期，并保留旧零件的故障描述，方便之后比较同类问题。
EOF
)

memory-hub --db "$search_db" add "$long_text" --title "气象站维护流程" --tag 示例
memory-hub --db "$search_db" search "离线校验"
memory-hub --db "$search_db" show 1
```

临时库中新建的记忆编号为 `1`：搜索结果会显示包含“离线校验”的完整正文，最后一条命令则按同一编号单独查看记录详情。换用已有数据库时，请将 `show 1` 中的编号替换为搜索结果实际显示的编号，并保证搜索与查看使用同一个数据库。

### 按编号查看同源上下文

将关键词搜索命中的记忆编号传给 `source-context`，即可查看同一来源下已保存的记忆，包括未命中关键词的记录。命令显示用于匹配的来源字段和值，按 `created_at` 字段值降序列出记忆，字段值相同时按编号从大到小排列，并标出所查询编号 `【当前命中项】`。默认列出全部同源记录，也可用 `--limit N` 限制返回数量，N 的范围为 1 到 500。限量包含所查询记录，剩余位置从其他同源记录中按 `created_at` 降序、编号降序选取最新记录，结果仍按该顺序显示。HTTP API 的 `/api/memories/{id}/source-context` 支持相同的 `?limit=N` 参数。命令以只读方式查询本地 SQLite，直接展示已保存的正文，无需访问原始网页、读取源文件或调用模型。命令行和 HTTP API 的限量示例见 [`examples/source_context/README.md`](examples/source_context/README.md)。

在仓库根目录执行 `uv sync --locked --group dev` 安装依赖后，可整段运行下面的示例。示例使用独立的临时数据库，结束后自动清理。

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
  uv run memory-hub --db "$source_context_db" add "游客中心通知：服务台在一楼。" \
    --source-url https://example.org/visitor-center --created-at 2026-12-07T09:00:00+08:00

  uv run memory-hub --db "$source_context_db" search "开放时间"
  uv run memory-hub --db "$source_context_db" source-context 2
)
```

搜索只命中编号 `2`。`source-context 2` 显示来源字段 `source_url` 和步道通知网址，依次列出编号 `3`、`2`、`1`，并标明中间的命中项。编号 `4` 来自游客中心通知，单独查询它时会显示该条记忆并提示此来源只有这一条记录。

无来源的记忆也会单独显示，并提示无法查找同源记录。编号不存在时，命令会报错并以非零状态退出。换用已有数据库时，请传入搜索结果中实际显示的编号，并确保搜索和上下文查询使用同一数据库。

### 版本历史快速示例：创建、连续更正、查看与对比

`correct --id <编号>` 直接指定需要更正的记忆，并交互输入新正文。每次更正都会创建新的版本编号，不会原地覆盖旧版本；旧正文、历史关系和来源都会保留。普通 `search` 默认只显示当前版本。`history <记忆编号>` 按从旧到新的顺序列出整条更正历史，展示每版编号、初始版本的创建时间、后续版本的更正时间，并标明当前版本；`history <记忆编号> --json` 的每条记录包含 `is_current`，只有当前版本为 `true`。`diff <记忆编号> <对比前版本编号> <对比后版本编号>` 比较该记忆更正链中两个版本的正文逐行差异和来源增删，也支持逆向比较；输出包含两个版本编号及已有时间信息。记忆编号用于限定更正链，两个版本编号须来自该记忆的历史。历史和差异查询不会修改记忆。

下面的完整流程依次完成安装、创建、连续更正、版本查询以及 CLI/API 对比。它会把仓库克隆到 `$TMPDIR` 下新建的临时目录，再安装锁定依赖；所有数据也放在这个临时目录中，结束时自动清理，不会修改默认个人数据库。需要 Git、`uv`、`curl` 和可用网络。记忆编号和版本编号均由数据库实际分配，示例不假设编号连续。由于 `correct` 是交互命令，示例用标准输入依次提供新正文和确认词“是”；它不支持 `--json`。

```sh
(
  set -eu
  temporary_root="$(cd -- "${TMPDIR:-/tmp}" && pwd)"
  workspace_dir="$(mktemp -d "$temporary_root/memory-hub-version-diff.XXXXXX")"
  api_pid=""
  cleanup() {
    if [ -n "$api_pid" ]; then
      kill "$api_pid" 2>/dev/null || true
      wait "$api_pid" 2>/dev/null || true
    fi
    rm -rf "$workspace_dir"
  }
  trap cleanup EXIT

  git clone https://github.com/zhyzx35607/personal-memory-hub.git "$workspace_dir/personal-memory-hub"
  cd "$workspace_dir/personal-memory-hub"
  uv sync --locked --group dev
  uv run memory-hub --help >/dev/null
  correction_db="$workspace_dir/memory.db"

  memory_id="$(uv run memory-hub --db "$correction_db" add "北岸步道东入口每日 08:00 开放。" --title "东入口开放时间" --tag 出行 --source-url https://example.org/north-bank-trail --json | uv run python -c 'import json, sys; print(json.load(sys.stdin)["id"])')"
  unrelated_id="$(uv run memory-hub --db "$correction_db" add "周五在图书馆归还借书。" --title "还书提醒" --json | uv run python -c 'import json, sys; print(json.load(sys.stdin)["id"])')"
  printf '%s\n' "北岸步道东入口每日 09:00 开放。" "是" | uv run memory-hub --db "$correction_db" correct --id "$memory_id"
  revision_id="$(uv run memory-hub --db "$correction_db" history "$memory_id" --json | uv run python -c 'import json, sys; print(json.load(sys.stdin)[-1]["id"])')"
  printf '%s\n' "北岸步道东入口每日 09:30 开放。" "是" | uv run memory-hub --db "$correction_db" correct --id "$revision_id"
  uv run memory-hub --db "$correction_db" search "北岸步道东入口"
  uv run memory-hub --db "$correction_db" history "$memory_id"
  versions_json="$(uv run memory-hub --db "$correction_db" history "$memory_id" --json)"
  old_version_id="$(printf '%s' "$versions_json" | uv run python -c 'import json, sys; print(json.load(sys.stdin)[0]["id"])')"
  new_version_id="$(printf '%s' "$versions_json" | uv run python -c 'import json, sys; print(json.load(sys.stdin)[-1]["id"])')"
  uv run memory-hub --db "$correction_db" diff "$memory_id" "$old_version_id" "$new_version_id"

  api_port=18000
  api_log="$workspace_dir/api.log"
  uv run memory-hub serve --db "$correction_db" --host 127.0.0.1 --port "$api_port" >"$api_log" 2>&1 &
  api_pid=$!
  api_base="http://127.0.0.1:$api_port"
  api_url="$api_base/api/records/$memory_id/version-diff?before=$old_version_id&after=$new_version_id"
  attempt=0
  until curl --fail --silent "$api_url" >/dev/null; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 50 ]; then
      cat "$api_log"
      exit 1
    fi
    sleep 0.1
  done
  printf '\nAPI 正文差异：\n'
  curl --fail --silent --show-error "$api_url" | uv run python -c 'import json, sys; result=json.load(sys.stdin); print(json.dumps({"memory_id": result["memory_id"], "before": {"id": result["before"]["id"], "content": result["before"]["content"]}, "after": {"id": result["after"]["id"], "content": result["after"]["content"]}, "current": {"id": result["current"]["id"], "content": result["current"]["content"]}, "changed": result["changed"], "unified_diff": result["unified_diff"]}, ensure_ascii=False, indent=2))'
  printf '\nAPI 同版比较：\n'
  curl --fail --silent --show-error "$api_base/api/records/$memory_id/version-diff?before=$new_version_id&after=$new_version_id" | uv run python -c 'import json, sys; result=json.load(sys.stdin); print(json.dumps({"changed": result["changed"], "unified_diff": result["unified_diff"], "message": result["message"]}, ensure_ascii=False, indent=2))'
  wrong_chain_url="$api_base/api/records/$memory_id/version-diff?before=$old_version_id&after=$unrelated_id"
  http_status="$(curl --silent --show-error --output "$workspace_dir/wrong-chain.json" --write-out '%{http_code}' "$wrong_chain_url")"
  printf '\n错误更正链响应（HTTP %s）：\n' "$http_status"
  cat "$workspace_dir/wrong-chain.json"
  [ "$http_status" = 400 ]
)
```

这里通过 `add --json` 读取记忆编号，通过同一记忆的 `history --json` 读取对比前、后的版本编号，并把每次更正的正文和确认答复送入交互式命令。`diff` 是已有的 CLI 子命令；本示例新增演示的是只读 HTTP API。两种方式都只比较同一更正链中的指定版本，交换版本编号即可逆向比较。示例服务在本机后台启动，结束时一并停止；端口 `18000` 若已被占用，请改用空闲端口。使用已有数据库时，创建、更正、查询历史和对比必须始终指向同一个 SQLite 文件，并在更正前核对原文、来源和候选正文。

差异标记中，`--- #编号` 和 `+++ #编号` 标出对比前、后的版本；`@@` 行标出差异所在范围；行首空格表示未变化的上下文，`-` 表示从对比前正文删除的行，`+` 表示对比后正文新增的行。例如，下面是 API 返回的中文多行正文差异，第一行保持不变：

```text
--- #121
+++ #123
@@ -1,2 +1,2 @@
 第一行：会议安排。
-第二行：旧时间 09:00。
+第二行：新时间 10:00。
```

API 路径为 `GET /api/records/{记忆编号}/version-diff?before={对比前版本编号}&after={对比后版本编号}`。路径中的记忆编号用于限定更正链，`before` 和 `after` 是该链中的两个版本编号；三者都必须属于同一记忆。响应中的 `before`、`after` 和 `current` 分别是对比前、对比后和当前版本记录，`changed` 表示正文是否不同，`unified_diff` 是逐行差异数组。以下省略版本记录中的其他元数据字段：

```json
{
  "memory_id": 120,
  "before": {"id": 121, "content": "第一行：会议安排。\n第二行：旧时间 09:00。"},
  "after": {"id": 123, "content": "第一行：会议安排。\n第二行：新时间 10:00。"},
  "current": {"id": 123, "content": "第一行：会议安排。\n第二行：新时间 10:00。"},
  "changed": true,
  "unified_diff": [
    "--- #121",
    "+++ #123",
    "@@ -1,2 +1,2 @@",
    " 第一行：会议安排。",
    "-第二行：旧时间 09:00。",
    "+第二行：新时间 10:00。"
  ]
}
```

若两个不同版本编号对应相同正文，接口仍返回两个不同编号的版本记录，但 `changed` 为 `false`、`unified_diff` 为空数组，并附带正文相同的提示；版本编号不同不代表正文一定不同。版本不存在时返回 HTTP 404，版本不属于指定记忆更正链时返回 HTTP 400。该接口只比较正文，不会修改记忆。

若所选版本的正文相同（包括对比前、后为同一版本），`diff` 明确提示正文相同；正文和来源都相同时还会提示“两个版本完全相同，无变化。”并正常成功退出。空正文也会正常显示差异。记忆编号或版本编号不存在、版本不属于所指定记忆的更正链时，`diff` 会失败并以非零状态退出；不会跨记忆或跨数据库拼接版本进行比较。`history` 和 `diff` 都是只读操作。使用已有数据库时，创建、更正、查询历史和对比必须始终指向同一个 SQLite 文件。

在仓库根目录运行以下冒烟检查，可用临时数据库验证版本历史、差异隔离和只读查询：

```sh
uv run python scripts/smoke_memory_version_history.py
uv run python scripts/smoke_memory_version_diff.py
```

### 查看历史、预览差异并恢复指定版本

在已有数据库中，按 `history` → `diff` → `restore-version` 的顺序操作：先从 `history` 输出中取得记忆编号，并选定要恢复的来源版本编号和当前版本编号，再用 `diff <记忆编号> <来源版本编号> <当前版本编号>` 只读比较两版正文。确认选对内容后，运行 `restore-version --id <当前版本编号> --version <来源版本编号>`。命令会先显示恢复预览，只有检查无误并在确认提示中输入“是”才会保存；其他输入或直接回车都会取消。三个编号必须来自同一数据库、同一条更正链；编号无效或版本不属于该记忆时，对比会失败，不会修改记忆。

恢复不会把旧记录直接设回当前，也不会覆盖历史，而是创建一个新的当前版本，并将其接在原当前版本之后。新版本的正文及标题、标签、来源、人物、项目等元数据来自所选来源版本，而不是当前版本；`diff` 只比较正文，不比较元数据。只能从当前版本恢复同一条更正链中的版本。

下面以 `120`、`121`、`123` 作为示例编号：请根据同一数据库的 `history` 输出替换它们，`120` 是记忆编号，`121` 是选定的旧版本编号，`123` 是当前版本编号；版本编号不必连续，且两个版本都必须属于记忆 `120` 的更正链。所有命令都必须使用同一个 `--db` 路径：

```sh
uv run memory-hub --db ./memory.sqlite3 history 120
uv run memory-hub --db ./memory.sqlite3 diff 120 121 123
uv run memory-hub --db ./memory.sqlite3 restore-version --id 123 --version 121
uv run memory-hub --db ./memory.sqlite3 history 120
```

运行恢复命令时，先核对预览中的当前版本和来源版本正文；只有确认无误后才输入“是”。保存后再次查看 `history`，确认原有版本仍在、恢复版本作为新的当前版本追加在末尾；需要核对恢复后的正文时，用 `show <恢复后版本编号>` 查看。若还未确认要恢复的内容，请停在 `history` 或 `diff`，它们不会修改记忆。

先按安装步骤执行 `uv sync --locked --group dev`，再在仓库根目录运行恢复冒烟检查。脚本仅使用临时数据库，验证预览取消、非法版本拒绝、确认恢复和历史保留，不会修改默认个人数据库：

```sh
uv run python scripts/smoke_memory_version_restore.py
```

安装完成后，也可激活项目虚拟环境，直接使用 `python` 运行同一检查：

```sh
. .venv/bin/activate
python scripts/smoke_memory_version_restore.py
```

## 按时间线浏览记忆

运行 `memory-hub serve`，在网页导航中打开“时间线”。页面会按日期归组记忆，并显示标题、摘要、标签和关联人物。选择“记录日期”可按保存时间回看；选择“事件发生日期”可按记忆中记录的事件日期回看，没有事件日期的记忆仍按保存时间显示。时间线按日期和记录时刻从新到旧排列。

在“年份和月份”中选择月份并点击“跳转到月份”，或在“具体日期”中选择日期并点击“跳转到日期”，即可查看对应时段。也可以填写人物姓名或标签，并与关键词、日期依据及日期范围组合筛选。点击记忆标题下方的“打开记忆”可进入详情页查看完整正文和来源；返回时间线时会恢复当时的筛选条件和滚动位置。

命令行 `timeline [关键词]` 支持关键词、可重复的 `--tag`、`--source` 和包含首尾日期的 `--after`/`--before`（也可写作 `--from`/`--to`）筛选。默认按记录日期分组；`--basis occurrence` 改按事件日期筛选和分组，缺少事件日期时回退到记录日期。可用 `--today` 或 `--last-seven-days` 选择所选时区的日期范围，`--timezone IANA` 指定时区；`--format` 可选 `text`、`markdown` 或 `json`，Markdown 可用 `--out PATH` 保存到文件。结果按日期、记录时刻和 ID 稳定地从新到旧排列；文本和 Markdown 会保留完整正文及已有来源，并显示最近更新时间和 `memory-hub history <记录编号>` 版本历史命令。

```sh
memory-hub timeline "河岸步道" --tag 旅行 --after 2026-06-01 --before 2026-06-30
memory-hub timeline --tag 旅行 --today --format markdown --out 今日旅行记忆.md
```

网页时间线支持人物筛选；命令行如需同时按人物筛选，可使用 `search --timeline`：

```sh
memory-hub search "" --person "联系人甲" --tag 沟通 --after 2026-06-01 --before 2026-06-30 --timeline
```

也可以按人物或项目查看完整关联时间线。查询词使用空字符串时，命令会按实体筛选所有符合条件的记忆，按日期从新到旧分组，并保留每条记录的来源；加 `--json` 可读取日期分组和来源字段。无匹配时，终端会显示“没有找到符合当前搜索条件的记忆。”。脱敏结果示例见 [`examples/entity_timeline/README.md`](examples/entity_timeline/README.md)。

```sh
memory-hub search "" --person "联系人甲" --timeline
memory-hub search "" --project "示例项目" --timeline
memory-hub search "" --person "联系人甲" --timeline --json
```

### 按项目和日期范围回顾记忆

MCP 工具 `project_timeline` 和 HTTP `GET /api/timeline` 都可按项目及日期范围筛选时间线。HTTP 查询使用 `project`、`after` 和 `before` 参数，例如 `/api/timeline?project=青栎项目&after=2026-04-10&before=2026-04-12`；首尾日期都包含在结果中。默认按记录日期筛选，指定 `basis=occurrence` 后按事件发生日期筛选；没有事件日期的记录会回退到记录日期。`timezone` 接受 IANA 时区名，默认使用服务进程本地时区，跨时区查询时建议显式指定。

下面在临时 SQLite 数据库中用正式 CLI 命令创建三条虚构项目记忆。记录日期分别为 4 月 10 日、12 日和 13 日，事件日期分别为 4 月 8 日、10 日和 12 日；脚本退出时会删除临时数据库。先在仓库根目录执行：

```sh
uv sync --locked --group dev
(
  set -e
  demo_dir=$(mktemp -d)
  trap 'rm -rf "$demo_dir"' EXIT
  db="$demo_dir/memories.sqlite3"

  uv run memory-hub --db "$db" add "青栎项目：确认首期范围" --title "确认首期范围" \
    --project "青栎项目" --created-at "2026-04-10T09:00:00+00:00"
  uv run memory-hub --db "$db" edit 1 --occurrence-date 2026-04-08
  uv run memory-hub --db "$db" add "青栎项目：调整交付计划" --title "调整交付计划" \
    --project "青栎项目" --created-at "2026-04-12T12:00:00+00:00"
  uv run memory-hub --db "$db" edit 2 --occurrence-date 2026-04-10
  uv run memory-hub --db "$db" add "青栎项目：完成阶段复盘" --title "完成阶段复盘" \
    --project "青栎项目" --created-at "2026-04-13T13:00:00+00:00"
  uv run memory-hub --db "$db" edit 3 --occurrence-date 2026-04-12

  uv run memory-hub serve --db "$db"
)
```

服务启动后，在另一个终端查询包含 4 月 10 日至 12 日的记录日期范围：

```sh
curl -G 'http://127.0.0.1:8000/api/timeline' \
  --data-urlencode 'project=青栎项目' \
  --data-urlencode 'after=2026-04-10' \
  --data-urlencode 'before=2026-04-12' \
  --data-urlencode 'basis=capture' \
  --data-urlencode 'timezone=UTC'
```

结果包含 `#2 调整交付计划`（4 月 12 日）和 `#1 确认首期范围`（4 月 10 日），不包含 4 月 13 日的 `#3`。在 MCP 客户端调用 `project_timeline` 时传入相同条件即可；其参数示例为 `{"project":"青栎项目","after":"2026-04-10","before":"2026-04-12","date_basis":"capture","timezone":"UTC"}`。将 `date_basis` 改为 `occurrence` 后，结果则是 `#3 完成阶段复盘`（4 月 12 日）和 `#2 调整交付计划`（4 月 10 日）；这说明日期范围会依据选定的记录日期或事件日期判断，而不是同时要求两种日期都落在范围内。MCP 结果中的 `id` 可作为 `note_id` 传给 `get` 读取原始记忆，`source_action.href` 保留已有网页详情定位。

若返回 `count: 0` 和空的 `groups`，先确认项目名称与记忆关联完全一致，再核对 `after`/`before` 是否使用 `YYYY-MM-DD`、起止顺序是否正确，以及是否需要改用 `basis=occurrence` 或调整 `timezone`。更完整的脱敏示例见 [`examples/project_timeline/README.md`](examples/project_timeline/README.md)；可运行 [`scripts/smoke_memory_project_timeline.py`](scripts/smoke_memory_project_timeline.py) 验证项目筛选、边界日期和记录/事件日期差异。

命令行结果已包含完整正文；需要单独查看或维护某条记忆时，可用 `show <记录编号>` 查看详情、`edit <记录编号> "修订后的正文"` 更新正文、`history <记录编号>` 查看版本历史。若记录有来源，`source-context <记录编号>` 可查找同一来源下的其他记忆；没有保存来源时不会臆造来源。没有匹配项时，终端和 Markdown 显示“未找到匹配的记忆。”，JSON 返回 `count: 0` 和空的 `groups`；无效日期或起始日期晚于结束日期会报错。不存在的标签是有效筛选条件，会得到空结果而不是报错。

### 从空库找回某月的旅行记忆

在新检出的源码目录中运行以下命令。示例用 `add` 新增两条记忆，再用 `edit --occurrence-date` 补上旅行日期。数据只写入临时库，按 `Ctrl+C` 停止服务后自动清理。

```sh
uv sync --locked --group dev
. .venv/bin/activate
(
  set -e
  demo_dir=$(mktemp -d)
  trap 'rm -rf "$demo_dir"' EXIT
  export MEMORY_HUB_DB="$demo_dir/memory.db"
  memory-hub add "河岸步道，东侧入口集合" --tag 旅行
  memory-hub edit 1 --occurrence-date 2026-06-12
  memory-hub add "湖边露营，南门集合" --tag 旅行
  memory-hub edit 2 --occurrence-date 2026-06-20
  memory-hub serve
)
```

1. 打开首页 `http://127.0.0.1:8000`，点击“时间线”。将“日期依据”设为“事件发生日期”，填写标签“旅行”和关键词“河岸步道”。
2. 在“年份和月份”选择 `2026-06`，点击“跳转到月份”。页面会列出关键词、标签和六月的起止日期，并显示“1 条记忆”。
3. 点击“打开记忆”查看原文，再点“返回时间线”，筛选条件和滚动位置会保留。
4. 点击“导出当前筛选为 Markdown”或“导出当前筛选为 JSON”可直接下载这条记忆。
5. 点击关键词旁的“×”，保留月份和标签，结果变为“2 条记忆”。点击“清除全部筛选”可回到完整时间线。

## 快速收集箱

运行 `memory-hub serve` 打开首页，在“快速收集”框中写下一句话或粘贴 `https://` 链接，点击“保存到收集箱”即可先保存再继续工作。首页显示未整理数量和最近收集内容；“查看全部收集”或导航中的“收集箱”会打开 `/inbox`，可在其中编辑内容、设置标签、批量给选中条目追加标签、补充正式记忆标题并转为可搜索的记忆，或丢弃不需要的条目。直接粘贴的网址会作为来源链接保留。

也可以直接调用本地 JSON API。新增收集内容只需提供正文或网址：

```sh
curl -X POST http://127.0.0.1:8000/api/inbox \
  -H 'Content-Type: application/json' \
  -d '{"content":"周五试用新的备份流程"}'

curl -X POST http://127.0.0.1:8000/api/inbox \
  -H 'Content-Type: application/json' \
  -d '{"content":"https://example.com/article"}'
```

列出未整理条目可使用 `GET /api/inbox?status=open&limit=100`，首页摘要由 `GET /api/inbox/summary` 提供。按返回结果中的收集编号，可以编辑正文或设置标签；`batch-tag` 会将标签追加到多条选中内容。转换为正式记忆时可提交标题和可选标签，之后用已有搜索功能查找：

```sh
curl -X POST http://127.0.0.1:8000/api/inbox/1/edit \
  -H 'Content-Type: application/json' -d '{"content":"整理后的备份流程记录"}'
curl -X POST http://127.0.0.1:8000/api/inbox/batch-tag \
  -H 'Content-Type: application/json' -d '{"ids":[1,2],"tags":["工作","待整理"]}'
curl -X POST http://127.0.0.1:8000/api/inbox/1/promote \
  -H 'Content-Type: application/json' -d '{"title":"备份流程"}'
memory-hub search "备份流程"
```

通过 `POST /api/inbox/{编号}/discard` 可丢弃未整理条目。收集箱页面和首页共用当前本地 SQLite 数据库，刷新页面后仍可继续整理。

## 语音备忘

启动 `memory-hub serve`，在网页导航中打开“语音备忘”（`/voice-capture`）。选择不超过 25 MiB 的 AAC、FLAC、M4A、MP3、OGG、WAV 或 WEBM 录音，点击“上传并转写”。转写完成后先校对或编辑文本，再填写标题和逗号分隔的标签，点击“确认保存为记忆”。

转写由本机 CPU 上的 faster-whisper 完成，安装项目依赖时会一并安装所需组件。首次转写会下载默认的 `small` 模型，因此首次使用需要能够访问 Hugging Face；之后模型会在本机缓存。若设备资源有限，可用 `MEMORY_HUB_WHISPER_MODEL=tiny` 选择较小模型后再启动服务：

```sh
MEMORY_HUB_WHISPER_MODEL=tiny memory-hub serve
```

保存后，转写文本会进入现有全文搜索和标签筛选流程。例如，录入时给记忆添加“待办”标签后，可在命令行搜索正文关键词或筛选标签：

```sh
memory-hub search "预算报告"
memory-hub search "" --tag 待办
```

原始录音保存在 SQLite 数据库文件旁的 `voice-audio/` 目录中；在网页搜索结果中打开对应记忆详情页即可播放录音。音频和记忆数据保存在本机，语音转写在本机执行。

## 智能集合

在浏览器搜索页设置关键词和筛选条件后，选择“保存为智能集合”并填写名称。之后可从侧栏打开集合，查看保存的条件和当前匹配的记忆。集合每次都会重新执行搜索，因此后来新增的匹配记忆也会自动显示。打开集合后可临时调整筛选条件，并选择是否将新条件保存到集合。

## 导出 Markdown 知识包

运行 `memory-hub serve` 并打开首页，在搜索结果中勾选要打包的记忆。导出面板会列出已选内容；可设置知识包标题，并为每条记忆填写“本次导出备注”，最后点击“下载 Markdown”保存单个文件。文件按标题组织内容，保留每条记忆的标签、已有备注和原始来源链接。新填写的备注只写入本次导出，不会改动记忆库。

命令行可按搜索结果中的记忆编号选择要打包的内容；将下面示例中的 `12`、`18` 换成你自己的编号。`--note` 可重复指定，格式为 `记忆编号=备注`：

```sh
memory-hub search "河岸步道"
memory-hub export-markdown 12 18 --note '12=适合春季周末散步' --note '18=出发前确认施工公告' --out 河岸步道.md
```

需要使用其他本地记忆库时，在命令前加 `--db`：

```sh
memory-hub --db ./memory.sqlite3 export-markdown 12 18 --out 河岸步道.md
```

省略 `--note` 时仍会保留记忆已有的标题、标签、正文、已有备注和原始链接。命令行填写的备注仅写入本次导出的文件，不会修改源记忆。

安装项目依赖后，运行 `python3 scripts/smoke-markdown-bundle.py` 可使用本地演示库副本，通过 CLI 搜索、选择并导出两条记忆，检查生成的 Markdown 文件内容；原始演示库不会被修改。

## 导出与备份

普通导出适合分享或后续处理；Markdown 归档备份用于把全部记忆恢复到另一 SQLite 数据库。普通 Markdown、JSON、CSV 导出只包含筛选出的记录，不能直接还原数据库。

### Markdown 归档恢复

迁移设备或从空数据库恢复全部记录时，把源库、归档文件和目标库分开指定。`export --format markdown` 省略筛选条件时会导出源库中的全部记忆；目标库可以是尚不存在的新 SQLite 文件，`import-markdown-archive` 会创建它并写入归档中的有效记录。不要把目标路径指向仍在使用的源库，恢复前后都保留原 SQLite 文件：

```sh
source_db=./原始-memory.sqlite3
target_db=./恢复后-memory.sqlite3
archive=./backup/全部记忆-归档.md

memory-hub --db "$source_db" export --format markdown --out "$archive"
memory-hub --db "$target_db" import-markdown-archive "$archive"
memory-hub --db "$target_db" search "要核对的关键词" --json
```

首次导入两条有效记忆时，终端会类似显示：

```text
Markdown 归档导入完成：新增 2 条记忆，跳过 0 条。
```

再次执行同一导入命令时，已存在的两条记录不会重复写入：

```text
Markdown 归档导入完成：新增 0 条记忆，跳过 2 条。
```

`新增` 是本次写入目标库的新记录数，`跳过` 是目标库中已经存在的完全匹配记录数。重复判定会比较正文、标题、标签、记录时间以及来源网址、来源文件、会话 ID、会话分支等结构化来源字段；导入不会覆盖目标库已有记录。归档中的 ID 只用于信息展示，不会复用为目标库的 ID。

需要机器可读的统计时，在导入命令末尾加 `--json`：

```sh
memory-hub --db "$target_db" import-markdown-archive "$archive" --json
```

JSON 至少包含 `added`、`skipped`、`records` 和 `items`：前两个字段是数量，`records` 列出本次新增记录的目标库编号和标题，`items` 则按归档记录给出 `added` 或 `skipped` 状态及对应编号和标题。

归档格式有明确边界：

- 只能把 `memory-hub export --format markdown` 生成的文件交给 `import-markdown-archive`；网页“导出 Markdown”、`export-markdown` 知识包、`import-markdown` 普通笔记导入，以及 JSON/CSV 普通导出都不是可恢复归档。
- 文件按 UTF-8 读取，首行必须严格为 `# Memory Export`；每条记录还需要导出结构和 `### Content` 正文段落。空文件或缺少该标题会报错。
- 格式合法但没有有效记录时，命令会正常结束并报告新增 0 条、跳过 0 条；无法识别或没有正文的记录不会被写入。

导入会保留标题、正文、标签、`created_at`、来源网址、来源文件、来源会话 ID 和来源会话分支。Markdown 归档便于跨数据库恢复；完整备份仍建议保留原 SQLite 数据库。可复制运行的双库恢复演练见 [`examples/markdown_restore/README.md`](examples/markdown_restore/README.md)。

### 普通导出

网页首页也可导出普通 Markdown：先按关键词、来源（链接、文件名或会话标识）、标签、人物、项目、书签文件夹以及开始和结束日期筛选，再勾选结果并点击“导出已选为 Markdown”。来源条件会匹配记忆中保存的来源信息。已选导出仅按勾选的记忆编号生成文件，不会附带当前筛选条件；没有勾选记录时，该按钮会禁用。若要导出当前筛选的全部结果，可点击“导出当前筛选为 Markdown”，最多 500 条；即使没有匹配记录，也会下载 Markdown 文件并显示“未找到符合条件的记忆。”

命令行可按编号或筛选条件导出 Markdown、JSON 或 CSV。编号可从 `memory-hub search` 的结果中查找；`--out` 指定保存路径，必要的上级目录会自动创建。省略 `--format` 时默认为 Markdown：

```sh
memory-hub export --format markdown --out ./backup/全部记忆.md
memory-hub export --tag 旅行 --format markdown --out ./backup/旅行记忆.md
memory-hub export --id 12 --out ./backup/记忆-12.md
memory-hub export --id 12 18 --format markdown --out ./backup/河岸步道.md
```

可以重复指定 `--tag`，导出结果必须同时带有全部指定标签（AND 筛选），适合整理多个主题的交集。例如，下面的命令只导出同时标记为“旅行”和“亲子”的记忆：

```sh
memory-hub export --tag 旅行 --tag 亲子 --format markdown --out ./backup/亲子旅行记忆.md
```

可运行以下命令生成可查看的多标签导出样例。数据库使用临时目录并在脚本结束时清理，导出文件保存在 `examples/tagged_export/output/`。

```sh
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/memory-hub-tagged-export-env" uv run --locked --group dev python examples/tagged_export/prepare.py
```

样例说明和自定义输出目录用法见 [`examples/tagged_export/README.md`](examples/tagged_export/README.md)。运行下面的冒烟脚本则会在隔离的临时 SQLite 数据库中，通过真实 CLI 验证多标签 Markdown/JSON 导出、空结果行为、导出文件可读取，以及源记忆数据保持不变：

```sh
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/memory-hub-tagged-export-env" uv run --locked --group dev python scripts/smoke_memory_tagged_export.py
```

`export` 支持可选的位置关键词或 `--query`（二者只能选一种）、可重复的 `--id ID` 和 `--tag`、`--person`、`--project`、`--source`、`--folder`、`--after`、`--before`、`--format markdown|json|csv` 与 `--out`；指定其他数据库时，可在子命令前加 `--db PATH`。关键词、编号、标签、人物、项目、来源、书签文件夹和日期条件可以组合使用；来源会匹配网址、来源文件名、会话标识或会话分支，日期范围的起止日期均包含在内，并按记忆的记录日期筛选。省略 `--out` 时，内容会输出到终端。下面的例子将筛选结果保存为 Markdown 文件：

```sh
memory-hub export "河岸步道" --tag 旅行 --source example.com --after 2026-06-01 --before 2026-06-30 --format markdown --out ./backup/六月旅行记忆.md
```

如需先检查筛选结果再写出复盘 Markdown，可使用 `--confirm`。CLI 会先预览匹配内容，并要求交互确认；确认后才写入 `--out` 指定的文件。关键词、`--source` 和日期范围可组合筛选，Markdown 保留标题、日期、来源、记录 ID 和正文。使用 `--confirm` 且没有匹配结果时不会生成文件。`YYYY-MM-DD` 是日期占位格式，执行前请替换为实际日期；不使用 `--confirm` 的既有 `export` 命令用法保持兼容：

```sh
memory-hub --db ./memory.sqlite3 export '关键词' --source '来源' --after 2026-06-01 --before 2026-06-30 --out ./复盘包.md --confirm
```

`--after` 和 `--before` 按记忆的记录日期筛选，起始与结束边界均包含在内。日期范围筛选导出的 Markdown 会保留记忆正文、标签和记录时间（以及来源）；无标签记录默认省略标签行，可加 `--show-untagged-placeholder` 在 Markdown 中明确显示“无标签”。未使用 `--confirm` 时，即使没有匹配项也会生成文件并显示“未找到符合条件的记忆”，使用 `--confirm` 时则不会创建文件。运行 `python scripts/smoke_memory_date_export.py` 可在临时数据库中验证日期边界、Markdown 内容及空结果提示。JSON 会保留记录编号、标题、正文、标签及可用的来源和记录时间等元数据。未指定筛选条件时导出全部记忆，或只指定一个标签时导出该标签下的全部记忆。`--out` 仅将导出内容写入目标文件，不会更改源数据库，也不能覆盖 SQLite 数据库文件。也可以将相同筛选条件导出为 JSON：

```sh
memory-hub export "河岸步道" --tag 旅行 --after 2026-06-01 --before 2026-06-30 --format json --out ./backup/六月旅行记忆.json
```

JSON 导出没有匹配项时，CLI 会提示“没有找到符合条件的记忆”，且不会创建或覆盖 `--out` 指定的文件，避免生成看似完整的空档案。省略 `--out` 时，JSON 结果会输出到终端；源 SQLite 数据库始终保持不变。

运行 `python scripts/smoke_memory_json_export.py` 可使用临时 SQLite 数据库，通过真实 CLI 验证关键词和标签筛选、JSON 内容、无匹配提示、空档案不生成以及原始记忆不变；脚本结束后会清理临时数据库，不会改动你的记忆库。`python scripts/smoke_memory_source_time_export.py` 另可验证来源和日期组合筛选、JSON/CSV 导出及 HTTP API。

指定 `--id` 时会导出所列编号的记忆。Markdown 未指定筛选条件，或 Markdown/JSON 指定至少一个标签时，不受 500 条数量上限限制；标签可与其他筛选条件组合。使用 `--confirm` 时也会完整导出匹配结果。其他 Markdown、JSON 和 CSV 导出最多返回 500 条记忆。若结果达到上限，请缩小筛选范围后分批保存。JSON 文件可用 Python 重新读取、格式化并验证语法：

```sh
python -m json.tool ./backup/六月旅行记忆.json > ./backup/六月旅行记忆-格式化.json
```

导出的 JSON 是记忆记录列表，包含编号、标题、正文、标签、来源和记录时间等字段；它只包含筛选出的记忆，不保存应用中的全部关联数据。

### 按主题导出本地记忆

`export --topic` 按主题筛选当前数据库中的记忆，并将匹配记录写入本地文件。分别用 `--format markdown` 或 `--format json` 选择格式，`--output` 指定目标文件；需要使用非默认数据库时，在 `export` 前添加 `--db PATH`：

```sh
memory-hub --db ./memory.sqlite3 export --topic 项目 --format markdown --output ./项目记忆.md
memory-hub --db ./memory.sqlite3 export --topic 项目 --format json --output ./项目记忆.json
```

Markdown 按记忆分节，展示标题、正文、记录编号、创建时间、更新时间、版本关系、标签和可用的来源信息。JSON 是记忆记录数组；每条记录包含 `id`、`title`、`content`、`tags`、`source`、`source_url`、`source_file`、`source_conversation_id`、`source_conversation_branch`、`created_at`、`updated_at`、`supersedes_id` 和 `is_current`。主题匹配使用完整标签名；更正后已被取代的旧版本不会出现在导出中。来源字段会按记录实际情况填写或为空：

```json
[
  {
    "id": 12,
    "title": "发布检查清单",
    "content": "发布后检查备份任务是否完成。",
    "tags": ["项目", "发布"],
    "source": "https://example.org/release-checklist",
    "source_url": "https://example.org/release-checklist",
    "source_file": null,
    "source_conversation_id": null,
    "source_conversation_branch": null,
    "created_at": "2026-06-12T09:00:00+00:00",
    "updated_at": "2026-06-12T09:00:00+00:00",
    "supersedes_id": null,
    "is_current": true
  }
]
```

若主题下没有匹配的记忆，CLI 会提示未找到结果，不会创建文件，也不会覆盖已有目标文件。导出只会在指定路径写出匹配内容，不会把它们合并成完整备份；需要完整备份时仍应保留 SQLite 数据库。

主题导出的 Markdown 和 JSON 都可能含有记忆正文、来源网址、文件路径或对话标识。内容在本机处理，但导出文件是可直接阅读的普通文件；请将其保存到受控位置，留意目标目录是否会同步到云端，并在分享前检查和删去敏感内容。

### 迁移主题 JSON 记忆包

若只需把一个主题下的记忆带到新设备或另一数据库，可从源库导出主题 JSON，再在目标库中预览并明确应用。`--topic` 必须使用完整标签名；例如，团队将发布复盘记忆统一标记为“移动应用发布”，即可只迁移这个主题，而不搬动源库中的其他记忆。以下示例使用独立路径，请按实际数据库和文件位置替换：

```sh
# 在旧设备或源库上导出主题包
memory-hub --db ./旧设备/memory.db export --topic "移动应用发布" \
  --format json --include-history --output ./transfer/移动应用发布.json

# 将 JSON 文件安全复制到新设备后，先检查目标库中的导入预览
memory-hub --db ./新设备/memory.db import-topic preview ./transfer/移动应用发布.json

# 检查预览内容及数量符合预期后，才明确执行写入
memory-hub --db ./新设备/memory.db import-topic apply ./transfer/移动应用发布.json

# 在目标数据库中搜索并核对导入的记忆
memory-hub --db ./新设备/memory.db search --tag "移动应用发布"
```

主题导出默认只包含当前记录；如需迁移更正前的历史版本，导出时加上 `--include-history`，这样导入时也能恢复这些历史版本。`import-topic preview FILE` 只检查导入计划，不会把包中的记忆写入目标库；确认记录正文、标签和来源符合预期后，再运行 `import-topic apply FILE`。导入会将包中的记忆加入指定目标 SQLite 数据库；`--db` 必须在预览、应用和后续搜索时都指向同一目标库。主题包只是源库中该标签匹配记录的快照，不是完整备份，也不迁移其他主题、独立知识关联、收件箱条目或语音附件。不要把目标库路径误指向仍在使用的源库；迁移前保留数据库备份，迁移后用搜索和详情检查结果。

主题 JSON 包是普通可读文件，可能含完整记忆正文、网址、文件路径或对话标识。只通过可信渠道传输，避免将文件放入自动云同步或公开共享目录；导入在本机进行不代表导出文件本身已加密。分享前请审阅并移除敏感内容。

### 组合筛选并导出 JSON 或 CSV

关键词、来源和日期范围可在同一条导出命令中组合使用。`--after` 和 `--before` 都包含指定日期，来源条件会匹配来源网址、文件名、会话标识或会话分支。`--format json` 和 `--format csv` 可将筛选结果分别保存为 JSON 或 CSV 文件。

以下示例在临时目录中创建独立 SQLite 数据库，加入一条匹配记忆和两条不符合日期或来源条件的记忆，再分别导出 JSON 和 CSV。脚本退出时会删除数据库及导出文件，不会写入默认个人数据库：

```sh
temp_dir="$(mktemp -d)"
trap 'rm -rf "$temp_dir"' EXIT
db="$temp_dir/memories.sqlite3"

memory-hub --db "$db" add "河岸步道春季开放时间" --title "步道开放安排" --source-url https://example.org/trail --created-at 2026-06-12T09:00:00+00:00
memory-hub --db "$db" add "河岸步道秋季安排" --title "秋季步道安排" --source-url https://example.org/trail --created-at 2026-09-12T09:00:00+00:00
memory-hub --db "$db" add "河岸步道春季开放时间" --title "其他来源的步道安排" --source-url https://other.example.net/trail --created-at 2026-06-12T09:00:00+00:00

memory-hub --db "$db" export "河岸步道" --source example.org --after 2026-06-01 --before 2026-06-30 --format json --out "$temp_dir/河岸步道.json"
memory-hub --db "$db" export "河岸步道" --source example.org --after 2026-06-01 --before 2026-06-30 --format csv --out "$temp_dir/河岸步道.csv"
```

HTTP API 可通过 `GET /api/export` 导出当前筛选结果，参数与搜索接口相同：`q`（或 `query`）、`source`、`tag`、`after`、`before`，以及可选的 `person`、`project`、`folder`；`format` 可设为 `markdown`、`json` 或 `csv`，默认为 `markdown`。日期格式为 `YYYY-MM-DD`，`after` 和 `before` 均包含边界日期。导出只读取筛选结果，不会修改记忆。CSV 与 JSON 均保留记忆编号、标题、正文、标签、来源及记录时间。例如：

```sh
curl --get 'http://127.0.0.1:8000/api/export' \
  --data-urlencode 'q=河岸步道' --data-urlencode 'source=example.org' \
  --data-urlencode 'after=2026-06-01' --data-urlencode 'before=2026-06-30' \
  --data-urlencode 'format=csv' --output ./backup/六月步道记忆.csv
```

### 生成选定记忆的上下文卡

上下文卡按你指定的记忆编号生成，可附加标题，并生成便于阅读和复制的 Markdown。卡片保留所选记忆的正文、时间、标签、人物、项目和来源信息，适合整理一组相关内容。

`--id` 可重复指定，并按给出的顺序排列记忆。也可以提供关键词并省略 `--id`，交互式终端会显示搜索候选项供你选择。`--out` 指定 Markdown 文件路径。导出前会预览完整卡片并要求确认；非交互终端或 JSON 输出时需添加 `--yes`。

上下文卡用于整理指定记忆。JSONL 便携备份用于迁移和恢复，会导出数据库中的全部记忆记录。若需要将记忆记录导出为可移植文件，请使用下方的备份命令。

生成上下文卡时，应用会从当前本地 SQLite 数据库读取指定记忆并在本机生成 Markdown。选择 `--out` 后，卡片写入你指定的本地文件。应用不会自动上传卡片或记忆内容。手动复制或分享卡片时，其中的选中记忆内容会随卡片一并分享。

安装项目后，可以从一个临时空数据库创建一条记忆并生成上下文卡。命令结束时会清理临时数据库，生成的 `selected-context.md` 留在当前目录。非交互终端使用 `--yes` 确认写入。

```sh
(
  set -e
  demo_dir=$(mktemp -d)
  trap 'rm -rf "$demo_dir"' EXIT
  db_path="$demo_dir/memory.sqlite3"
  uv run memory-hub --db "$db_path" add "河岸步道从东侧入口集合" --title "周末散步" --tag 旅行
  uv run memory-hub --db "$db_path" context-card --id 1 --title "周末散步上下文" --out ./selected-context.md --yes
)
```

### JSONL 逐行备份与恢复

JSONL 文件采用 UTF-8 编码，首行为版本标识，之后每行是一条记忆对象。`origin_id` 必须是正整数，`content` 必须是非空文本，`created_at` 和 `updated_at` 必须是 ISO-8601 时间；标题、标签、人物、来源、类型、固定时间 `pinned_at`、到期日 `expires_on` 等字段可按需提供。下面是文件头和最小记录示例：

```jsonl
{"format":"memory-hub-jsonl","version":1}
{"origin_id":1,"title":"出门提醒","content":"雨天带折叠伞","created_at":"2026-06-13T09:30:00+08:00","updated_at":"2026-06-13T09:30:00+08:00","tags":["生活","出行"],"pinned_at":null,"expires_on":null}
```

下面从指定源数据库导出，再预览并恢复到另一数据库；将 `--db` 后的路径替换为自己的 SQLite 文件路径：

```sh
memory-hub --db ./memory.db backup export --format jsonl --out ./memory-backup.jsonl
memory-hub --db ./restored-memory.db backup preview ./memory-backup.jsonl
memory-hub --db ./restored-memory.db backup restore ./memory-backup.jsonl --duplicates skip --conflicts skip
```

预览不会导入记忆记录，但可能创建或初始化指定的目标数据库；它会报告新增、重复、冲突和无效记录数量，加上 `--json` 可查看格式错误详情。确认预览结果后，运行 `backup restore` 才会将备份记录写入目标库。对重复项或冲突项必须明确指定 `--duplicates skip|keep-both` 或 `--conflicts skip|keep-both`：`skip` 保留目标库原有记录，`keep-both` 则把备份记录作为另一条记忆加入，不覆盖原记录。无效行会报告行号和原因，其余有效记录仍可继续处理。导入会保留记录中的固定及到期设置；空行会被忽略。将重复项和冲突项都设为 `skip` 可安全地重复运行恢复命令。

运行 `python scripts/smoke_memory_import_preview.py` 可通过真实 CLI 和隔离 SQLite 数据库验证首次预览、确认写入、重复预览、格式错误统计及新进程中的持久化查询；脚本会自动清理临时文件。

### 可移植备份与恢复

使用 `backup export` 将源数据库中的全部记忆记录导出为可移植备份文件。下面的完整示例会建立两份临时演练数据库，先制造一条同来源冲突，再预览、保留冲突双方，并重复导入验证重复项可安全跳过：

```sh
mkdir -p ./backup-demo
memory-hub --db ./backup-demo/source.sqlite3 add '雨天步行时带一把折叠伞' --title '出门提醒' --tag 生活 --tag 出行 --source-url https://example.com/rain --created-at 2026-06-13T09:30:00+08:00
memory-hub --db ./backup-demo/source.sqlite3 backup export --format json --out ./backup-demo/memory-backup.json

# 目标库已有相同来源但正文不同的记录；先预览冲突，再选择同时保留两条。
memory-hub --db ./backup-demo/target.sqlite3 add '目标设备已有的雨天提醒' --title '本地版本' --source-url https://example.com/rain
memory-hub --db ./backup-demo/target.sqlite3 backup preview ./backup-demo/memory-backup.json
memory-hub --db ./backup-demo/target.sqlite3 backup restore ./backup-demo/memory-backup.json --conflicts keep-both

# 再次预览会显示重复项；明确选择跳过后，原有记录不会被覆盖。
memory-hub --db ./backup-demo/target.sqlite3 backup preview ./backup-demo/memory-backup.json
memory-hub --db ./backup-demo/target.sqlite3 backup restore ./backup-demo/memory-backup.json --duplicates skip
```

备份保留记忆记录的编号、标题、正文、标签、来源、类型和时间等信息，可作为 JSON 或 JSONL 文件携带到其他设备。它不是 SQLite 数据库文件的逐字节副本，也不包含独立的知识关联、未整理收件箱条目等数据；如果需要迁移这些内容或数据库旁的 `voice-audio/` 语音附件目录，请另行备份。

迁移真实数据库时，将示例中的源库路径替换为实际的 SQLite 路径。默认源库路径为 `${XDG_DATA_HOME:-$HOME/.local/share}/memory-hub/memory.db`；若使用 `MEMORY_HUB_DB` 或其他 `--db` 路径，请以实际路径为准。将备份文件复制到目标设备后，先预览，再恢复到另一 SQLite 数据库：

```sh
memory-hub --db ./restored-memory.db backup preview ./memory-backup.json
memory-hub --db ./restored-memory.db backup restore ./memory-backup.json
```

预览会列出新增、重复和冲突记录，并显示标题、来源、标签、正文摘要及分类原因。目标库中已有重复记录时，需明确选择如何处理；`--duplicates skip` 表示跳过重复记录，`--duplicates keep-both` 表示保留副本。记录存在冲突时，需明确决定冲突处理方式；`--conflicts skip` 表示跳过备份记录，`--conflicts keep-both` 表示保留两条记录，不会改写目标库原记录。只有检测到对应的重复项或冲突项时，才需要提供相应选项；不存在这类记录时可省略对应选项。

运行 `python scripts/smoke_memory_backup_restore.py` 可通过真实 CLI 和临时 SQLite 数据库验证 JSON 导出、恢复预览、新增／重复／冲突处理、元数据保留及恢复后的搜索与详情查询。

## 整理主题摘要

运行 `memory-hub serve`，在搜索页输入关键词，或按标签、人物筛选记忆。勾选要整理的多条记忆后，选择“创建主题摘要”。摘要会按记忆时间和来源组织为可读内容，并为引用保留可打开的原始记忆链接。

创建后可编辑标题和正文，也可调整摘要引用的记忆，再保存到本地 SQLite 数据库。保存的摘要可通过搜索找到并再次打开；摘要中的引用链接会进入对应的记忆详情页。摘要编辑只保存主题摘要本身，不会改写被引用的原始记忆。

## 串联相关记忆

在浏览器中搜索并打开一条记忆，在详情页的“知识脉络”区域输入另一条记忆的标题或关键词，点击“搜索记忆”，再从结果中选择目标。可以填写一条不超过 300 字的关联说明后点击“关联”，也可以不填写说明直接建立关联。关系不区分方向：两条记忆的详情页都会显示同一项关联和说明；点击关联标题可打开对方。你可以在任一侧编辑说明或移除关联，操作会同时反映在另一侧。搜索结果可直接进入记忆详情，再继续沿知识脉络浏览。

例如，先分别保存一条项目背景和一条决策记录，再从其中一条的详情关联另一条，并说明“这项决定依据了项目背景中的时间安排”。之后从任一条记忆打开详情，都能顺着关联找到另一条；不需要复制原文。

也可用命令行创建、从两端查看、修改说明和移除关联：

```sh
memory-hub links add <记忆编号> <关联记忆编号> --description "这项决定依据了项目背景中的时间安排"
memory-hub links list <记忆编号>
memory-hub links list <关联记忆编号>
memory-hub links edit <记忆编号> <关联记忆编号> --description "补充后的关联说明"
memory-hub links remove <记忆编号> <关联记忆编号>
```

若要从一条记忆开始，按层级浏览已明确建立的关联，可使用 `browse`。默认最多浏览两层；也可显式指定深度：

```sh
memory-hub links browse <起点编号> --depth 2
```

命令行会显示每条可达记忆的编号、标题、所在层级和从起点到该记忆的关联路径。添加 `--json` 可查看结构化结果：每项包含 `id`（记忆编号）、`title`（标题）、`depth`（距起点的层数）和 `path`（从起点到该记忆的编号序列）。遍历按最短路径逐层进行；同一记忆只返回一次。

网页 API 也可创建、从任一端查看并移除关联：

```sh
curl -X POST http://127.0.0.1:8000/api/records/12/knowledge-links \
  -H 'Content-Type: application/json' \
  -d '{"related_id":18,"description":"这项决定依据了项目背景中的时间安排"}'
curl http://127.0.0.1:8000/api/records/12/knowledge-links
curl http://127.0.0.1:8000/api/records/18/knowledge-links
curl -X DELETE http://127.0.0.1:8000/api/records/12/knowledge-links/18
```

也可通过 HTTP API 查询从指定记忆出发的关联路径。`depth` 为可选参数，默认值为 `2`：

```sh
curl 'http://127.0.0.1:8000/api/records/12/knowledge-graph?depth=2'
```

响应为 JSON 对象，包含 `start`（起点记忆的 `id` 和 `title`）、`depth`（本次查询的最大层数）和 `memories`（关联记忆数组）。数组中的每项包含 `id`、`title`、`depth` 和 `path`，分别表示关联记忆编号、标题、距起点的层数，以及从起点编号到该记忆编号的最短关联路径；同一记忆只返回一次。深度必须是正整数，`depth=0` 会被拒绝并返回 HTTP 400。

两端查看会显示同一项关联说明；修改或移除时，两个编号可按任一顺序填写。创建关联时，两条记忆都必须存在；重复创建会被拒绝（CLI 报错，API 返回 HTTP 409），可改用 `links edit` 或 API 的 `PATCH` 更新说明。创建时若记忆不存在，CLI 会提示找不到记忆，API 返回 HTTP 404；移除不存在的关联也会报错（API 返回 HTTP 404）。关联只保存记忆之间的关系和简短说明，不会复制或改写记忆正文。

安装项目依赖后，运行 `python scripts/smoke_memory_links.py` 可启动真实网页服务，用临时数据库创建两条记忆并关联，重启服务后检查双向浏览、移除关联及数据状态。

## 自动发现相关记忆

运行 `memory-hub serve` 后，从搜索结果、时间线或其他记忆入口打开一条记忆详情。“相关记忆”区域会在本机根据当前记忆的标题、正文和标签，从同一个 SQLite 数据库中挑选内容相近的旧记录，并显示标题、日期、匹配摘要和原记录标签。推荐依据标题和正文中的共同内容等线索，不要求记忆拥有相同标签。点击“打开原记忆”即可查看其完整内容和来源。

如果某条推荐明显无关，可点击该条旁的“隐藏推荐”。该设置按当前记忆分别保存，之后再次打开这条详情时仍会隐藏它。相关记忆由已有本地记录计算，无需额外导入数据或连接外部服务。

## 浏览记忆关系图

在任一记忆详情页打开“记忆关系图”，即可从当前记忆查看本地已保存的人物、标签和明确建立的记忆关联，也可查看应用根据同一 SQLite 数据库中标题、正文和标签计算的相关记忆推荐。选择节点可继续展开相邻内容；点击记忆节点会打开原记忆详情，点击人物或标签节点会进入对应的筛选结果。使用“返回起点”可回到最初打开的记忆。图中只使用本地记录和现有关联，不会为展示图表虚构人物、标签或记忆关系；没有关联的类型不会显示为节点。

例如，先保存几条围绕同一主题的记忆，并为它们使用相同标签、关联共同人物，再通过“知识脉络”建立需要明确串联的记忆关系：

```sh
memory-hub add "联系人甲介绍了河岸步道的开放时间" --tag 河岸步道 --person 联系人甲
memory-hub add "河岸步道周末的公交班次较少" --tag 河岸步道 --person 联系人甲
memory-hub add "志愿者建议从东侧入口集合" --tag 河岸步道 --person 联系人甲
memory-hub add "雨天时河岸步道部分路段会封闭" --tag 河岸步道 --person 联系人甲
memory-hub add "整理河岸步道的周末出行清单" --tag 河岸步道 --person 联系人甲
memory-hub search "河岸步道"
memory-hub serve
```

在网页搜索结果中打开其中一条记忆，进入关系图后可先展开“联系人甲”或“河岸步道”，再从出现的关联记忆继续探索。若希望两条记忆之间出现明确的记忆关联，可在详情页“知识脉络”区域手动关联，或使用 `memory-hub links add <记忆编号> <关联记忆编号>`；关系图分别标出已保存的明确关联和本地计算的相关记忆推荐，详情页仍是查看和编辑记忆正文的入口。

## 审阅相似记忆

相似记忆审阅只检查普通笔记，根据标题和正文相似度列出待人工核对的候选组；候选不代表一定重复，也不会自动修改或删除记录。可以从网页导航中的“相似记忆审阅”打开，也可以从记忆搜索、详情和标签页面进入。网页审阅页支持按关键词或标签缩小候选范围；每组会并排显示原文、标签、日期和来源，方便核对。

确认合并前，选择要保留的主记录并编辑最终正文。点击“确认合并”后，主记录的编号保留，被并入记录的标签、人物和来源信息会一并保留；合并前的原文与来源也可在合并结果中查看。合并完成后可从页面链接搜索更新后的记忆。若内容相近但用途不同，点击“分别保留这些条目”会记录审阅决定并将该组从待审列表中移除；记忆不会被删除或改写。

### 按实体只读筛选

若只想查看关联到某个人物或项目的相似记忆候选，可使用 `duplicates list --entity`。人物和项目按完整名称匹配，忽略大小写及首尾空白。将 `<db>` 替换为数据库路径，将 `<entity>` 替换为人物或项目名称；相似度阈值默认是 `0.48`：

```sh
memory-hub --db <db> duplicates list --entity "<entity>" [--threshold N] [--json]
```

例如：

```sh
memory-hub --db ./memories.sqlite3 duplicates list --entity "联系人甲" --threshold 0.48
```

这是只读查询，只列出候选，不会写入审阅决定、合并或改动记忆。相似度和候选原因只是供人工检查潜在重复或冲突的线索，不代表已证实重复或语义矛盾，也不是自动处置结果。文本输出有三种情况：找到候选组时会显示相似度、阈值、候选原因、每条原记录的创建时间和可用来源；实体没有关联记忆时会提示“没有找到关联实体……的记忆。”；实体有匹配记忆但没有达到阈值的候选时会显示关联记忆数量，并提示没有找到疑似重复或冲突组。加 `--json` 时输出候选组数组；没有候选组时输出 `[]`，不会区分上述两种无候选原因。

可查看 `examples/memory_review/` 中包含三种输出的可复现示例，并运行 `python scripts/smoke_memory_review.py` 验证正式 CLI 的实体筛选、原文与来源保留及只读状态。

### 只读文本相似查询

若只想根据一段文字查找相近记忆候选，可运行 `duplicates find`。将 `<db>` 替换为数据库路径，将 `<text>` 替换为要查找的文字；`--threshold` 默认是 `0.30`，`--limit` 默认是 `10`：

```sh
memory-hub --db <db> duplicates find '<text>' [--threshold 0.30] [--limit 10]
```

例如：

```sh
memory-hub --db ./memories.sqlite3 duplicates find "河岸步道开放时间" --threshold 0.30 --limit 10
```

返回的相似匹配仅供人工检查，不代表内容重复；此只读查询不会合并、删除或更新任何记忆。可查看 `examples/similar_memory_review/` 中的示例，并运行 `python scripts/smoke_memory_similar_review.py` 验证。

命令行可列出候选组、标记分别保留或合并记录。空数据库中尚无候选；可先用临时数据库添加两条相近记忆来试用，结束后删除临时数据：

```sh
duplicate_dir="$(mktemp -d)"
duplicate_db="$duplicate_dir/memory.db"
trap 'rm -rf "$duplicate_dir"' EXIT

memory-hub --db "$duplicate_db" add "Each Friday, rotate the archive backup and verify a restore from the saved copy." --title "Friday archive backup runbook"
memory-hub --db "$duplicate_db" add "On Friday, rotate the archive backup and verify restoring the saved copy." --title "Archive backup Friday checklist"
memory-hub --db "$duplicate_db" duplicates list --threshold 0.48
```

先查看候选并用 `show` 核对完整记录，再决定操作。`keep` 会标记该组已审阅但不改动记录；`merge` 的第一个编号是合并后保留的主记录，后续编号是要并入的记录，合并正文必须由你明确提供。将下面的示例编号替换为候选中实际的记忆编号；临时示例库中两条记录的编号为 `1` 和 `2`：

```sh
memory-hub --db "$duplicate_db" show 1
memory-hub --db "$duplicate_db" show 2
```

确认它们应分别保留时，标记这组已审阅：

```sh
memory-hub --db "$duplicate_db" duplicates keep 1 2
```

确认它们应合并时，明确选择主记录并提供最终正文：

```sh
memory-hub --db "$duplicate_db" duplicates merge 1 2 --content "根据原文整理后的最终正文"
memory-hub --db "$duplicate_db" search "合并正文中的关键词"
```

`--threshold` 可调整候选相似度门槛，默认值为 `0.48`。CLI 列表支持相似度门槛，不提供网页审阅页的关键词和标签筛选。合并后主记忆可照常搜索；使用 `--json` 可查看合并结果及原始来源信息。

在源码目录安装开发依赖后，可运行网页服务与 HTTP 接口烟雾验证：

```sh
uv sync --locked --group dev
uv run python scripts/smoke-duplicate-review.py
```

脚本使用临时 SQLite 数据库启动真实 `memory-hub serve` 网页服务，并由 Chromium 实际打开审阅页、查看候选及完整原文、点击“分别保留这些条目”和“确认合并”，再通过首页搜索表单重新检索。脚本还独立核对来源原文、来源网址和标签均可追溯，并检查浏览器错误；不使用 mock 请求或内部函数替代网页入口。运行结束会清理临时数据，不会修改个人数据库。

## 创建与复习卡片

在网页中搜索并打开一条记忆，在详情页选中原文片段，填写问题和答案后创建卡片。卡片会关联来源记忆并使用来源记忆已有的标签；可在同一详情页修改问题、答案或摘录，也可暂停、恢复和删除。打开导航中的“今日复习”，按“待复习”“已安排”“已暂停”或“全部卡片”筛选状态，再按来源记忆的标签浏览；先回忆问题，再逐张揭示答案，选择“记住了”或“再看一次”记录熟悉程度和下次复习时间。卡片上可直接打开来源记忆，也可展开来源内容和摘录回看上下文。

命令行也可查看、创建、编辑、评分和删除卡片：

```sh
memory-hub cards today
memory-hub cards list --status due
memory-hub cards create 12 "SQLite 事务提供什么保证？" "一组操作要么全部成功，要么全部回滚。" --excerpt "事务保证一组数据库操作要么全部成功，要么全部回滚。"
memory-hub cards edit 3 --question "事务如何保证操作一致性？"
memory-hub cards answer 3 --remembered
memory-hub cards answer 4 --again
memory-hub cards delete 3
```

`cards create` 的首个参数是来源记忆编号，之后依次填写问题和答案；`--excerpt` 可指定来源摘录，省略时使用答案。`cards edit` 至少需要提供一个 `--question`、`--answer` 或 `--excerpt`。`cards answer` 使用卡片编号，`--remembered` 表示记住了，`--again` 表示再看一次。`cards list --status` 支持 `all`、`due`、`scheduled` 和 `paused`，分别表示全部、待复习、已安排和已暂停。示例中的记忆编号和卡片编号需要替换为你自己的实际编号。

演示用的原创记忆和卡片见 [`examples/review_cards/示例.md`](examples/review_cards/示例.md)。执行 `python scripts/smoke_review_cards.py` 可启动真实应用，通过 HTTP 服务和命令行检查卡片创建、标签筛选、评分、来源记忆回看及重启后的数据库持久化。

## 导入自己的 ChatGPT 对话

在 ChatGPT 的数据控制中导出数据，找到 `conversations.json`，先预览会话数量、标题和可用分支：

```sh
memory-hub import-chatgpt ./conversations.json --preview
```

确认后导入。再次导入时可跳过已保存的会话：

```sh
memory-hub import-chatgpt ./conversations.json --apply
memory-hub import-chatgpt ./conversations.json --skip-existing
```

可以用 `--branch 会话ID=分支ID` 选择指定路径，也可以用 `--conversation 会话ID` 只导入选定会话。导入后使用普通搜索查找原句，并通过详情页按顺序阅读上下文：

```sh
memory-hub search "你记得的原句"
memory-hub show <记录编号>
```

仓库提供完全自写的微型示例文件，可用于预览和导入：

```sh
memory-hub import-chatgpt examples/conversation_import/conversations.json --preview
memory-hub import-chatgpt examples/conversation_import/conversations.json --apply
```

导入格式和分支结构见 [`examples/CONVERSATION_IMPORT.md`](examples/CONVERSATION_IMPORT.md)。

## 导入本地 Markdown 笔记

`memory-hub import-markdown` 可以把一个 `.md` 文件或目录中的本地 Markdown 日记导入当前 SQLite 数据库。目录会递归扫描，扩展名不区分大小写，文件按路径排序后逐个处理。整个流程只读取本地 Markdown 并写入本地 SQLite，不调用模型、不连接外部服务或网络。

### 安装并准备示例文件

在仓库根目录安装锁定依赖。项目需要 Python 3.10 或更高版本，推荐使用 `uv` 管理环境：

```sh
uv sync --locked --group dev
uv run memory-hub --help
```

Markdown 文件使用 UTF-8 编码。文件开头可以放 YAML 风格的 front matter。`tags` 支持逗号分隔值、方括号列表或逐行 `- 标签`，导入时会与命令行的 `--tag` 合并。front matter 不会写入正文。首个一级标题会成为记忆标题并保留在正文中，没有一级标题时使用不含扩展名的文件名。front matter 中的 `title` 不会覆盖这个规则。文件名严格以有效的 `YYYY-MM-DD` 开头时，该日期会写入 `occurrence_date`，供按事件日期回顾使用。无法识别日期的文件仍可导入，预览会显示相应提示。

### 完整临时目录示例

下面的 Bash 示例可从仓库根目录直接执行。所有文件和 SQLite 数据库都放在临时目录中，退出时自动清理；预览、导入及查询使用同一个临时数据库。示例会先预览文件，再用 `--yes` 明确确认导入；随后按关键词和来源路径查询 JSON，核对正文、事件日期和相对来源路径。未修改的文件再次导入时会被跳过；修改来源文件后再次导入时会显示冲突并保留旧记忆：

```sh
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
database="$tmpdir/memory.sqlite3"
notes="$tmpdir/notes"
mkdir -p "$notes/2025/04"

cat > "$notes/2025/04/2025-04-13-恢复演练.md" <<'EOF'
---
tags: [日记, 备份]
---
# 恢复演练

完成离线恢复演练，确认归档可用。
EOF

cat > "$notes/2025-02-30-无效日期.md" <<'EOF'
# 无效日期仍可导入

这份 Markdown 可导入，但文件名不是有效日历日期。
EOF

uv run memory-hub --db "$database" import-markdown "$notes" --preview-only
uv run memory-hub --db "$database" import-markdown "$notes" --yes
uv run memory-hub --db "$database" search "离线恢复演练" \
  --source "2025/04/2025-04-13-恢复演练.md" --json
uv run memory-hub --db "$database" import-markdown "$notes" --yes

cat > "$notes/2025/04/2025-04-13-恢复演练.md" <<'EOF'
---
tags: [日记, 备份]
---
# 恢复演练

补充验证恢复后的服务检查步骤。
EOF

uv run memory-hub --db "$database" import-markdown "$notes" --yes
uv run memory-hub --db "$database" search "离线恢复演练" --json
uv run memory-hub --db "$database" search "服务检查步骤" --json
```

预览不会创建或写入指定数据库；无效日期文件会显示“无法识别日期，仍可按普通 Markdown 导入”，但仍可正常导入。首次导入后，查询结果 JSON 中的 `occurrence_date` 应为 `2025-04-13`，`source_file` 应为相对于 `$notes` 的 `2025/04/2025-04-13-恢复演练.md`。再次导入未修改的文件会跳过它。修改该来源文件后，导入会明确报告来源冲突，另存新版本并保留旧记忆，因此最后两条搜索分别能找到旧版和新版正文。

### 预览、确认和取消导入

`--preview-only` 只读取文件并打印文件名、标题、正文预览和读取错误，不会新增或修改任何记忆：

```sh
uv run memory-hub --db ./markdown-diary.sqlite3 import-markdown ./notes/ --preview-only
```

省略 `--preview-only` 和 `--yes` 时，命令会先显示同一份预览，再询问是否确认。输入 `是`、`y` 或 `yes` 才会写入，直接回车或其他输入都会取消：

```sh
uv run memory-hub --db ./markdown-diary.sqlite3 import-markdown ./notes/
```

脚本、CI 等非交互场景应使用 `--yes` 明确确认。`--tag` 可以为本次导入的每条记忆追加标签，也可以重复指定：

```sh
uv run memory-hub --db ./markdown-diary.sqlite3 import-markdown ./notes/ --yes --tag 个人日记 --tag 2026-12
```

导入结果会逐文件显示新记忆编号、跳过原因或失败原因。目录中某个文件读取失败时，其他可读文件仍会继续导入，命令以退出码 `1` 报告部分失败。空目录会显示没有可导入 Markdown。相同来源路径且导入内容、标题、标签和日期都未变化时，重复执行会跳过该文件并保持幂等。相同来源路径的内容发生变化时会明确提示“来源冲突”，创建新的记忆记录并保留原记录。

### 查询导入的记忆

从导入结果中取得编号后，可以用 `show` 查看完整记录，用 `search` 按关键词、标签或来源文件查询：

```sh
uv run memory-hub --db ./markdown-diary.sqlite3 search "离线恢复演练"
uv run memory-hub --db ./markdown-diary.sqlite3 search --tag 日记
uv run memory-hub --db ./markdown-diary.sqlite3 search "备份" --tag 备份 --source 2026-12-18-备份演练.md
uv run memory-hub --db ./markdown-diary.sqlite3 show <记忆编号>
```

搜索关键词会匹配标题、正文和标签。重复指定 `--tag` 时必须同时包含所有标签。`--source` 会匹配记忆保存的来源网址、文件名或相对于 Markdown 导入目录的路径。单文件导入使用文件名作为来源，目录导入会保留目录内的相对路径，例如 `2026/12/2026-12-18-备份演练.md`。普通搜索默认隐藏已归档记录，可用 `--archive-status archived` 查看归档记录，或用 `--archive-status all` 查看全部记录。默认最多返回 20 条，使用 `--limit` 调整数量，`--json` 输出结构化结果：

```sh
uv run memory-hub --db ./markdown-diary.sqlite3 search "备份" --limit 50 --json
```

检索只读取已有记录，不会因为查询而新增、编辑或删除记忆。若数据库来自旧版本，首次打开时应用可能先完成必要的结构迁移。没有匹配项时，命令会显示没有找到符合当前搜索条件的记忆。

### 文件处理规则

- 传入单个 `.md` 文件时只处理该文件，传入目录时递归处理所有 Markdown 文件。
- 文件必须能按 UTF-8 读取。无法读取的文件会单独报告错误，不会阻止其他文件。
- 每个有效文件对应一条记忆，正文、标题、front matter 标签和 `--tag` 标签会一起保存。
- 预览阶段不会写入记忆库。确认导入后才会写入，取消确认不会留下记录。
- 导入成功后可以立即用 `search` 查询。相同来源路径的未变化文件会在再次导入时跳过。文件内容、标题、标签或日期发生变化时会新增一条记录，旧记录仍保留，应用按来源路径识别这类重复导入。

### 搬迁本地来源目录

移动本地来源目录后，可更新记忆库中的本地来源路径。操作前先备份当前 SQLite 数据库、保留旧目录副本，并确认新目录中的文件完整可用。此命令只更新数据库中的来源路径，不移动文件或改写记忆正文；它会映射位于旧根目录内的绝对路径，也会将历史相对路径按相同相对位置映射到新根目录。相对路径本身不包含旧根目录信息，因此确认前务必检查完整预览。只有新目录中对应文件存在且可安全映射的记录才会更新，目标缺失的记录会保持不变；旧目录外的绝对路径、网页来源和不支持的 Windows 路径会在预览计划中列为“跳过”，保持不变。下例先额外导出便携备份，再运行不带 `--confirm` 的预览命令：

```sh
uv run memory-hub --db ./memory.sqlite3 backup export --out ./memory-before-relocation.jsonl
workspace_root="$(pwd -P)"
old_root="$workspace_root/old-root"
new_root="$workspace_root/new-root"
uv run memory-hub --db ./memory.sqlite3 relocate-sources --old-root "$old_root" --new-root "$new_root"
```

核对预览中的旧、新根目录及待更新结果无误后，再显式确认执行：

```sh
uv run memory-hub --db ./memory.sqlite3 relocate-sources --old-root "$old_root" --new-root "$new_root" --confirm
```

将示例根目录替换为实际路径；搬迁、查询和导出命令应使用同一个数据库。完成后用新根目录的绝对路径筛选查询，并导出带来源的 Markdown 核对：

```sh
uv run memory-hub --db ./memory.sqlite3 search --source "$new_root" --limit 50
uv run memory-hub --db ./memory.sqlite3 export --source "$new_root" --format markdown --out ./source-relocation-check.md
```

导出文件包含匹配记忆的正文和来源，核对后请妥善处理。

先按安装步骤准备项目依赖，再从仓库根目录运行本地来源搬迁烟雾测试。脚本通过真实 CLI、临时目录和临时 SQLite，验证预览不写入、确认后仅来源路径变化的数据不变性、历史绝对及相对路径、查询与导出，不调用外部模型或服务：

```sh
python3 scripts/smoke_relocate_local_sources.py
```

仓库提供真实 CLI 烟雾测试，可验证单文件和递归目录、中文一级标题、front matter 标签、历史文件名日期、无效日期提示、空目录、预览不创建数据库、部分失败、重复导入幂等、来源变化冲突与原记忆保留、导入后查询以及跨进程持久化。测试通过临时目录和临时 SQLite 运行，结束后自动清理；导入路径仅使用本地文件与 SQLite，不调用模型或外部服务：

```sh
uv run python scripts/smoke_markdown_note_import.py
```

## 导入浏览器书签

可直接导入浏览器导出的 Netscape 书签 HTML 文件。先预览标题、网址和文件夹层级，确认后再保存：

### 导出书签 HTML

- Chrome：打开“书签管理器”，点击右上角菜单并选择“导出书签”。
- Microsoft Edge：打开“收藏夹”，点击右上角菜单并选择“导出收藏夹”。
- Firefox：打开“管理书签”，选择“导入和备份”中的“导出书签到 HTML”。
- Safari（macOS）：在菜单栏选择“文件”→“导出书签”。

导出后，在个人记忆库页面打开“导入书签”，上传保存的 HTML 文件。预览文件夹树后，可以选择要导入的文件夹和条目；已有相同链接会标记出来，可在确认时选择跳过。导入完成后，页面会显示本次新增的记忆，打开结果即可继续搜索或访问原始链接。

```sh
memory-hub import-bookmarks preview ./bookmarks.html
memory-hub import-bookmarks apply ./bookmarks.html
```

浏览器页面也支持上传：运行 `memory-hub serve`，打开“导入书签”，选择导出的 HTML 文件并检查预览，再执行导入。预览会列出不同网址数、重复网址组数和多出的重复收藏数；导入结果会分别显示新增和已存在的数量，相同网址不会重复生成记忆。搜索时，单个文件夹名可匹配路径中的任意层级，填写完整路径会连同其子目录一起筛选。书签详情页可补写个人备注并打开原网页。首版只保存书签标题、网址和文件夹路径，不抓取网页正文，也不需要浏览器扩展。

仓库中的原创示例包含 5 个书签条目、中文目录、多层级文件夹和 3 个不同网址，可用于检查预览与重复处理。预览应显示 1 组重复网址、多出 2 条重复收藏。首次导入应显示新增 3 条、已存在 2 条；再次导入应显示新增 0 条、已存在 5 条：

以下示例将数据库写入 `$TMPDIR`，不会改动默认个人数据库：

```sh
: "${TMPDIR:?请先将 TMPDIR 设置为可写的临时目录}"
bookmark_db="$TMPDIR/bookmark-demo.sqlite3"
memory-hub --db "$bookmark_db" import-bookmarks preview examples/bookmark_import/bookmarks.html
memory-hub --db "$bookmark_db" import-bookmarks apply examples/bookmark_import/bookmarks.html
memory-hub --db "$bookmark_db" search "Python 3 官方文档" --folder "学习资料"
memory-hub --db "$bookmark_db" search "MDN 中文文档" --folder "学习资料/网页开发"
```

启动 `memory-hub serve` 后，按“导入书签 → 按标题搜索 → 按文件夹筛选 → 打开详情补写备注 → 打开原网页”检查完整流程。重复导入同一文件时，新增数量应为 0，原备注会保留。

安装项目依赖后，运行 `uv run python scripts/smoke-bookmark-import.py` 可用临时数据库执行 CLI 和真实服务的 HTTP 接口检查。CLI 部分预览 5 条书签（3 个不同网址、1 组重复网址、多出 2 条重复收藏），首次导入新增 3 条、已有 2 条，再次导入新增 0 条、已有 5 条。HTTP 部分只选择“学习资料/网页开发”文件夹中的两条书签，新增 2 条；随后选择全部条目并跳过已有链接，新增 1 条、跳过 4 条。脚本还检查搜索、详情备注、原网址链接和服务重启后的数据持久化；它通过 HTTP 接口调用服务，不自动操作浏览器。

要验证真实 Chromium 页面交互，可运行 [`examples/bookmark_import/README.md`](examples/bookmark_import/README.md) 中的可选浏览器冒烟流程：从首页上传示例 HTML，预览并切换文件夹、条目选择后导入 5 条书签（新增 3 条、合并 2 条重复网址），核对中文标题、原始链接和多层文件夹路径；重启后再次导入时识别并跳过全部 5 条已有书签，确认没有生成重复记忆，最后再次重启检查搜索和原网址打开流程。

## 今日回顾、按日回顾与周回顾

“今日回顾”从当前本地数据库组合三组记忆：最近 7 天新增的记录、较早且没有标签或已有 30 天未更新的记录，以及少量较早但近期整理过的记录，帮助你每天几分钟补充整理并重新发现旧内容。旧记录按当天稳定抽取，刷新页面不会更换；默认取 5 条近期新增、5 条久未整理和 3 条重新发现的记忆，当天已经开始回顾的条目会继续留在页面。运行 `memory-hub serve` 后，从首页导航打开“今日回顾”，也可直接访问 `/today-review`。在卡片上可补充或修改标签、填写本次回顾的简短备注、打开原记忆详情，并将条目标记为已回顾；页面会显示当天完成数量。标签会更新到记忆本身，备注和已回顾状态按日期记录在同一 SQLite 数据库中，刷新页面或重启服务后仍会保留。安装项目依赖后，可运行下面的真实服务冒烟脚本检查分组、编辑、详情跳转和持久化：

```sh
uv run python scripts/smoke-daily-review.py
```

“按日回顾”使用现有的 `timeline` 命令按记录日期查找记忆（默认 `--basis capture`）。查看某一天时，将 `--after` 和 `--before` 设为同一天；连续一周则指定起日及六天后的结束日期。默认采用系统本地时区，也可用 `--timezone Asia/Shanghai` 指定 IANA 时区。日期范围包含首尾两天：从所选时区起日的 `00:00`（含）至结束日期次日的 `00:00`（不含）；跨夏令时仍按日历日计算，不将每天固定为 24 小时。`--today` 查看该时区今天保存的记录，`--last-seven-days` 查看包含今天的最近七个日历日。

结果按日期、真实记录时刻和记录 ID 稳定降序排列，显示带时区偏移的记录时间、ID、标题、完整正文和已有来源；没有匹配项或没有来源时会明确提示。查询只读打开已有 SQLite 数据库，不新建或迁移数据库、不修改记忆，也不调用模型。日期必须为 `YYYY-MM-DD`，无效日期或起始日期晚于结束日期时会报错退出。以下示例只向 `$TMPDIR` 下的独立临时库写入两条完全虚构的记忆，演示 2026 年 12 月 7 日单日和 12 月 7 至 13 日连续七天的回看；安装项目依赖后可整段运行，结束时自动清理：

```sh
(
  set -e
  : "${TMPDIR:=/tmp}"
  demo_dir=$(mktemp -d "$TMPDIR/memory-date-timeline.XXXXXX")
  trap 'rm -rf "$demo_dir"' EXIT
  demo_db="$demo_dir/memory.sqlite3"

  uv run memory-hub --db "$demo_db" add \
    "虚构演练：备份恢复检查通过，耗时 12 分钟。" \
    --title "演练备份检查" --tag 工作 \
    --created-at "2026-12-07T09:00:00+08:00" \
    --source-url "https://example.com/date-review-demo"
  uv run memory-hub --db "$demo_db" add \
    "虚构演练：补充备份校验记录，留下两项待核对问题。" \
    --title "演练复盘记录" --tag 工作 \
    --created-at "2026-12-13T20:00:00+08:00" \
    --source-url "https://example.com/date-review-demo"

  uv run memory-hub --db "$demo_db" timeline \
    --after 2026-12-07 --before 2026-12-07 --timezone Asia/Shanghai
  uv run memory-hub --db "$demo_db" timeline \
    --after 2026-12-07 --before 2026-12-13 --timezone Asia/Shanghai
  uv run memory-hub --db "$demo_db" timeline \
    --after 2026-12-07 --before 2026-12-13 --timezone Asia/Shanghai \
    --format markdown --out "$demo_dir/timeline.md"
  uv run memory-hub --db "$demo_db" show 1
  uv run memory-hub --db "$demo_db" source-context 1
)
```

全新临时库的两条记录编号依次为 `1`、`2`：单日查询命中 `1`，连续七天查询命中两条；`show 1` 查看完整记录，`source-context 1` 可找回同来源的另一条记忆。换用已有数据库时，应使用时间线实际显示的 ID，并保持各命令的 `--db` 一致。按已保存的来源网址、文件路径、对话编号或分支可回到原网页、文件或对话；没有保存来源时不会臆造来源。

可叠加关键词、`--tag` 和 `--source` 筛选；`--basis occurrence` 改按事件日期回顾，缺失事件日期时回退到记录日期。`--format markdown` 保留正文和来源，搭配 `--out PATH` 导出；省略 `--out` 则在终端显示 Markdown。运行 `python3 scripts/smoke_memory_date_timeline.py` 可检查单日、连续七天、时区边界、降序排列与只读行为；原有 `python3 scripts/smoke_memory_timeline.py` 还覆盖来源预览及 Markdown 导出。脚本均使用临时合成数据，不读取或改动默认记忆库。

HTTP JSON API 的 `GET /api/timeline` 也支持关键词（`q`、`query` 或 `text`）、重复的 `tag`、`person`、`source`、包含边界的 `after`/`before`（别名 `from`/`to`）、`date` 单日查询，以及 `range=today|last-seven-days`。`basis=occurrence` 或 `date_basis=occurrence` 可按事件日期查询；默认按记录日期。API 默认采用服务进程的本地时区，可通过 `timezone` 参数指定 IANA 时区。分组和组内结果按日期、记录时刻和 ID 从新到旧排列：

```sh
curl 'http://127.0.0.1:8000/api/timeline?range=today'
curl 'http://127.0.0.1:8000/api/timeline?range=last-seven-days'
curl 'http://127.0.0.1:8000/api/timeline?date=2026-12-07&timezone=Asia%2FShanghai'
curl 'http://127.0.0.1:8000/api/timeline?q=河岸步道&tag=旅行&tag=工作&person=联系人甲&source=example.com&after=2026-12-07&before=2026-12-15&basis=occurrence&timezone=Asia%2FShanghai'
```

API 无匹配时返回 `count: 0` 和空的 `groups`；无效日期、日期边界逆序或互斥参数同时使用时返回 HTTP 400。不存在的标签仍是有效筛选条件，只会得到空结果。

周回顾页可选择起始日期并生成连续 7 天的回顾，页面会按主题整理该周的记忆。每条回顾内容保留原记忆详情入口，点击后可查看完整正文、标签和来源信息。也可通过 `?week_start=YYYY-MM-DD` 指定周起始日，例如 `/weekly-review?week_start=2026-12-01`。

命令行也可使用 `memory-hub weekly-review [--week YYYY-MM-DD] [--timezone IANA] [--out PATH]` 查看周回顾。它只读本机 SQLite 中已有的记忆，不会修改记录；结果保留原文、记录 ID 和标签，不调用模型生成总结，终端提示为中文。默认回顾上一完整自然周（周一至周日）；`--week` 可填写目标自然周中的任意日期作为锚点，`--timezone` 可指定计算周范围的 IANA 时区。安装依赖后可直接运行；若已安装命令行工具，可将 `uv run python -m memory_hub` 替换为 `memory-hub`：

```sh
# 冷启动：在源码仓库根目录安装锁定的开发依赖，然后回顾上一完整自然周
uv sync --locked --group dev
uv run python -m memory_hub weekly-review

# 2026-12-16 是目标周内的任意日期；该周为 2026-12-14（周一）至 2026-12-20（周日）
uv run python -m memory_hub weekly-review --week 2026-12-16 --timezone Asia/Shanghai

# 将同一周的回顾导出为 Markdown 文件
uv run python -m memory_hub weekly-review --week 2026-12-16 --timezone Asia/Shanghai --out ./weekly-review.md
```

运行 `uv run python scripts/smoke_memory_weekly_review.py` 可在临时 SQLite 数据库中通过真实 CLI 验证周边界、上一完整周默认范围、Markdown 导出、空结果提示及源记忆保持不变；脚本使用合成记录并自动清理临时数据。

## 往年今日

运行 `memory-hub serve` 后，从首页导航打开“往年今日”。页面默认按浏览器本地日期，查找往年同月同日保存的记忆，并按年份展示原始日期、正文摘要和标签。可以指定回顾日期，也可以查看以该日期为中心、前后三天共七个日历日的记录；跨年范围会自然衔接上一年或下一年。标签筛选可进一步缩小结果，选择多个标签时需同时匹配。例如，`/on-this-day?date=2025-12-31&mode=week&tag=工作` 会查看 2025 年 12 月 31 日附近的七日范围；也可重复 `tag` 参数指定多个标签。卡片可打开原记忆详情，已有语音附件仍通过详情页播放。没有匹配内容时，页面会显示中文空状态。

回顾使用记忆保存时间 `created_at`，按浏览器本地时区换算日期；不使用 `occurrence_date` 事件日期，也不创建新的记忆记录。页面只读已有内容，因此筛选、播放和打开详情不会改动原始记忆。闰日同日回顾只匹配真实的 2 月 29 日记录；七日范围以闰年日历计算，非闰年不会出现不存在的 2 月 29 日记录。

需要准备跨年份例子时，可通过已有的记忆创建命令填写记录时间和标签，再用指定日期检查同日分组及跨年七日范围：

```sh
memory-hub add "往年今日示例：整理旅行照片" --tag 旅行 --created-at "2019-12-30T12:00:00"
memory-hub add "往年今日示例：记录返程安排" --tag 旅行 --created-at "2020-01-02T12:00:00"
memory-hub serve
```

打开 `/on-this-day?date=2025-12-30&mode=week&tag=旅行` 可查看这两条记录；移除 `mode=week` 后只显示 12 月 30 日的记录。`--created-at` 接受 ISO-8601 记录时间；没有时区偏移的时间按本机本地时间解释。常规新增记忆省略该参数即可使用当前记录时间。

也可以直接使用命令行回顾往年同日记忆；省略 `--date` 时使用本地今天，当前年份及未来年份的记录不会显示：

```sh
memory-hub on-this-day --date 2025-12-30 --tag 旅行
memory-hub on-this-day --date 2025-12-30 --tag 旅行 --json
```

命令行输出正文摘要；需要查看完整正文时，可使用输出中的 `memory-hub show <id>`。需要按指定时区换算记录日期时，可增加 `--timezone`，例如 `--timezone Asia/Shanghai`。

运行 `uv run python scripts/smoke_memory_on_this_day.py` 可在临时 SQLite 数据库中通过真实 CLI 验证默认与指定日期、按年份分组、排除目标年及未来记录、相邻日期、空结果提示和闰日匹配；脚本仅使用合成记录并自动清理临时数据。

在源码目录启动网页应用后，可从首页导航进入以上回顾页面：

```sh
uv run memory-hub serve
```

## 创建并回看个人周报

运行 `memory-hub serve`，打开 `http://127.0.0.1:8000/weekly-digest`，或从页面导航进入“知识周报”。页面默认选择本周周一至周日，也可以设定任意起止日期，并按记忆类型或标签筛选。点击“生成/载入周报”后，页面会汇总范围内的新增记忆、重要标签和关联人物；条目默认全选，可取消不需要的内容。编辑周报标题和正文后点击“保存周报”，内容、筛选日期和所选记忆编号会写入当前 SQLite 数据库。

回看时设置相同的起止日期，再点击“生成/载入周报”，页面会载入已保存的标题、正文和条目选择。保存的数据在服务重启后仍可继续编辑。周报条目保留“打开原记忆详情”链接，点击可返回完整记忆；“下载 Markdown”可将当前周报保存为文件。

知识周报页面默认汇总日期范围内的全部记忆，也可仅查看网页收藏或笔记，并按标签筛选；日期范围包含首尾两天，多个标签需同时匹配。命令行 `weekly-digest` 可预览或导出按日期筛选的网页收藏或笔记 Markdown，网页收藏的原始来源链接也会保留在文件中：

```sh
# 将 2026 年 12 月 1 日至 7 日（含首尾日期）的网页收藏导出为 Markdown
memory-hub weekly-digest --from 2026-12-01 --to 2026-12-07 --type bookmark --out 本周网页收藏.md

# 同时按多个标签筛选笔记；不指定 --out 时会在终端显示 Markdown
memory-hub weekly-digest --from 2026-12-01 --to 2026-12-07 --type note --tag 阅读 --tag 工作
```

`--type` 可指定 `note`（笔记）或 `bookmark`（网页收藏）；省略时包含这两种类型。`--tag` 可重复指定多个标签，结果需同时匹配这些标签。`--out` 指定 Markdown 文件路径；省略时 Markdown 会输出到终端。起止日期均为包含边界的 `YYYY-MM-DD` 日期。

## 待读清单

已保存的记忆和导入的网页书签都可以加入待读清单。书签作为带有原网址的记忆记录保存，加入清单后仍可从详情页打开网页。在记忆详情页可快捷设置“待读”“阅读中”或“已读”，并记录阅读进度和个人短评。浏览器导航中的“待读清单”支持按状态筛选。命令行可按记录编号添加、查询和更新条目：

```sh
memory-hub reading add <记忆编号>
memory-hub reading list
memory-hub reading list --status 阅读中
memory-hub reading update <记忆编号> --status 阅读中 --progress 35 --review "先读了方法部分，后续核对数据来源"
memory-hub reading update <记忆编号> --status 已读 --progress 100
```

状态参数可使用中文“待读”“阅读中”“已读”，也兼容 `todo`、`reading` 和 `done`。`--progress` 接受 0 到 100 的百分比，`--review` 保存个人短评；添加后也可以用更新命令补充或修改这些信息。查询结果可加 `--json` 输出 JSON。需要切换数据库时可使用 `--db PATH` 或 `MEMORY_HUB_DB`。

## 给记忆关联人物并查看相关记录

运行 `memory-hub serve` 并打开任一记忆详情。在“相关人物”区域输入“联系人甲”或“联系人乙”等称呼，然后点击“关联人物”；如果人物已存在，可从输入提示中快速选择。无需预先建立联系人资料。要把多条记忆归到同一人物名下，逐条打开详情并关联同一个姓名：

```sh
memory-hub add "联系人甲确认了交付时间，周五前答复" --tag 会面
memory-hub add "与联系人甲讨论后续合作安排" --tag 合作
memory-hub serve
```

在浏览器中打开刚创建的两条记忆详情，分别关联“联系人甲”。详情页可移除不再需要的人物关联。搜索结果会显示人物标签，点击标签即可打开人物页。人物页按时间汇总关联记忆，点击“打开记忆”可回到对应详情。也可以在命令行按人物筛选：

```sh
memory-hub search "合作" --person "联系人甲"
```

人物关联只保存人物与已有记忆之间的关系，不复制或改写原文。若还需要联系人备注、会谈记录和待聊话题，可继续使用下方介绍的联系人功能。

如果还需要保存会谈笔记、备注和待聊话题，可以继续使用联系人页。联系人页把与某个人相关的已有记忆、自己写下的会谈记录和待聊话题集中在一起。姓名、别名和内容都由用户手动维护，应用不会推断敏感关系，也不会自动创建提醒或复习卡。

启动浏览器应用后，点击导航中的“联系人”进入联系人列表。创建联系人时填写姓名、可选的显示名称和逗号分隔的别名；打开联系人页可编辑这些信息和备注。要添加沟通背景，可以在记忆详情中关联人物，也可以在联系人页搜索已有记忆并手动关联。关联内容按时间展示，点击“打开来源记忆”可回到原记忆详情。

见面前可在联系人页手动添加待聊话题；聊过后将对应话题标记为已聊。页面提供可复制的交流前回顾单，汇总联系人备注、关联记忆原文和未完成的话题，便于快速准备。会谈后可补充自己的沟通记录，再按需关联当次讨论对应的原记忆。

也可用命令行创建联系人、别名并按已有记忆编号关联：

```sh
memory-hub add "和联系人甲讨论了场地的开放时间" --tag 沟通
memory-hub people add "联系人甲" --alias 常用称呼
memory-hub people link <联系人编号> <记忆编号>
memory-hub people show <联系人编号>
```

浏览器页面还支持联系人备注、话题管理和复制回顾单。命令行通过 `memory-hub people --help` 查看可用操作。

## 收件箱、项目与交接资料包

先把想法放入收件箱，再决定是否提升为可搜索记忆：

```sh
memory-hub capture "决定新的备份策略" --tag 工作
memory-hub review --date today
memory-hub review --date today --promote <收件箱编号>
```

Markdown 文件或目录也可以导入，每个文件成为一条记忆。YAML frontmatter 可提供标签，标题按正文首个一级标题或文件名确定：

```sh
memory-hub import-markdown ./notes/
memory-hub project create "网站发布"
memory-hub project link "网站发布" <记录编号> --kind decision
memory-hub project brief "网站发布" --format markdown --out launch.md
```

项目资料包适合把已经保存的记忆整理成一份可持续维护、方便交接的项目材料。它与项目简报分开保存：可以填写项目说明，编辑背景、已做决定和待处理事项，将搜索到的记忆作为有序引用加入或移除，并为每条引用补充独立备注。资料包不是模型自动生成的摘要，章节、引用和备注都由用户选择或编辑；资料包引用保留记忆标题、记录日期、原始来源和正文快照，移除引用不会删除源记忆。

先在搜索结果或记忆详情中加入需要的记忆，再到浏览器导航的“项目资料包”打开或新建资料包。资料包会持久化保存在当前 SQLite 数据库中，之后可以继续编辑。来源记忆后来被修改时，页面或 `show` 会提示引用快照已过期，但不会自动覆盖资料包中的内容；只有用户主动执行刷新，才会用源记忆的当前标题、正文、日期和来源更新该引用。导出的 ZIP 是导出时的离线快照，后续修改源记忆或资料包都不会悄悄改写已有文件。

也可以通过命令行查看和维护资料包。导出会生成包含项目总览、三个编辑章节以及引用正文的中文 Markdown ZIP 压缩包：

```sh
memory-hub project-pack list
memory-hub project-pack create "城市步道地图" --description "整理河岸步道资料，供志愿者交接维护"
memory-hub search "河岸步道" --json
memory-hub project-pack add <资料包编号> <记忆编号> --note "交接时先核对入口和公交站" --position 1
memory-hub project-pack edit <资料包编号> --background "面向周末徒步者，首批聚焦河岸步道"
memory-hub project-pack edit <资料包编号> --decisions "首版只覆盖三条河岸步道，并标注饮水点"
memory-hub project-pack edit <资料包编号> --next-steps "核对季节性封闭日期；复核公交站名称"
memory-hub project-pack show <资料包编号>
memory-hub project-pack note <资料包编号> <引用编号> "已核对入口照片，待补公交信息"
memory-hub project-pack order <资料包编号> <引用编号1> <引用编号2> <引用编号3>
memory-hub project-pack refresh <资料包编号> <引用编号>
memory-hub project-pack remove <资料包编号> <引用编号>
memory-hub project-pack export <资料包编号> --out handover.zip
```

`project-pack note` 用于修改某条引用的用户备注（传入空字符串可清除备注），`order` 要求传入该资料包的全部引用编号并按目标顺序排列，`remove` 只移除引用，`refresh` 才会用源记忆的当前内容更新引用快照。`list`、`show`、`edit`、`add`、`note`、`remove`、`order`、`refresh` 和 `export` 均支持 `--json`；别名 `project-packs` 也可用于以上命令。导出的 ZIP 包含 `项目资料总览.md`（背景、已做决定、待处理事项和引用清单）以及 `引用记忆/` 下按顺序编号的 Markdown 文件。按交接示例命名约定，可从 [`examples/project_handoff` 交接示例说明](examples/project_packs/README.md) 进入；本仓库实际随附的目录名是 `examples/project_packs`，其中的三条记忆均为原创虚构内容，并附有导入命令。

### 项目资料包 HTTP API

启动本地服务后，项目资料包 API 使用 JSON 保存同一 SQLite 数据库中的资料包；`{pack_id}` 是资料包编号，`{memory_id}` 是源记忆编号，`{reference_id}` 是资料包内的引用编号。编辑接口只更新请求中出现的字段，字段名使用 API 形式的 `next_steps`（CLI 对应 `--next-steps`）：

```sh
memory-hub serve --db ./memory.sqlite3
BASE_URL=http://127.0.0.1:8765

# 列出、新建、查看资料包
curl "$BASE_URL/api/project-packs"
curl -X POST "$BASE_URL/api/project-packs" \
  -H 'Content-Type: application/json' \
  -d '{"name":"城市步道地图","description":"供下一位维护者接手"}'
curl "$BASE_URL/api/project-packs/{pack_id}"

# 编辑说明、背景、决定和待办；可只发送其中一个或几个字段
curl -X PATCH "$BASE_URL/api/project-packs/{pack_id}" \
  -H 'Content-Type: application/json' \
  -d '{"background":"首批聚焦河岸步道","decisions":"首版只覆盖三条路线","next_steps":"复核封闭日期和站点名称"}'

# 加入记忆、调整引用顺序、修改引用备注
curl -X POST "$BASE_URL/api/project-packs/{pack_id}/memories" \
  -H 'Content-Type: application/json' \
  -d '{"memory_id":{memory_id}}'
curl -X POST "$BASE_URL/api/project-packs/{pack_id}/order" \
  -H 'Content-Type: application/json' \
  -d '{"reference_ids":[{reference_id_1},{reference_id_2}]}'
curl -X PATCH "$BASE_URL/api/project-pack-references/{reference_id}" \
  -H 'Content-Type: application/json' \
  -d '{"note":"交接时先核对入口和公交站"}'

# 发现来源变化后主动刷新；也可以移除引用，但不会删除源记忆
curl -X POST "$BASE_URL/api/project-pack-references/{reference_id}/refresh" \
  -H 'Content-Type: application/json' -d '{}'
curl -X DELETE "$BASE_URL/api/project-pack-references/{reference_id}"

# 下载离线 Markdown ZIP
curl -o handover.zip "$BASE_URL/api/project-packs/{pack_id}/download.zip"
```

浏览器页面入口是 `/project-packs`；以上 API 和页面都遵循同一套快照规则：源记忆变化只产生过期提示，不会自动改写引用，需调用刷新接口或执行 CLI `refresh`。完整的真实应用流程可运行 `uv run python scripts/smoke-project-packs.py` 验证；它使用临时 SQLite 数据库检查页面、搜索、持久化、引用排序、ZIP 内容以及移除引用后源记忆仍存在。

## 浏览器、API 与 MCP

`memory-hub serve` 会启动本地浏览器页面和 JSON API。搜索页、时间线、人物页、项目页、收件箱、待读清单、今日复习和 `/records/<编号>` 详情页共用同一 SQLite 数据库。详情页可按顺序查看导入对话的消息及其来源信息。

MCP 客户端可通过标准输入启动：

```sh
memory-hub mcp
```

它提供记忆搜索与读取、收件箱、人物、项目和上下文包工具。需要切换数据库时，可设置 `MEMORY_HUB_DB`。

MCP 工具 `export_memories` 支持关键词、来源、标签、人物、项目、文件夹及日期组合筛选，可返回 Markdown 或 JSON；`GET /api/export` 也支持这些筛选条件，并可额外返回 CSV。

## 开发与验证

```sh
uv sync --locked --group dev
uv run ruff check .
uv run pytest
uv run python scripts/smoke_memory_ci_recovery.py
uv run python scripts/smoke-inbox.py
uv run python scripts/smoke-markdown-bundle.py
uv run python scripts/smoke_memory_markdown_export.py
uv run python scripts/smoke_memory_markdown_import.py
uv run python scripts/smoke_memory_markdown_restore.py
uv run python scripts/smoke_memory_source_context.py
uv run python scripts/smoke_memory_correction.py
python scripts/smoke_memory_timeline.py
uv run python scripts/smoke_memory_weekly_review.py
uv run python scripts/smoke_review_cards.py
uv run python scripts/smoke-contact-context.py
uv run python scripts/smoke-reading-queue.py
uv run python scripts/smoke-project-packs.py
```

记忆 Markdown 导出冒烟脚本会在临时 SQLite 数据库中通过真实 CLI 验证全量导出、单标签筛选、标签与日期组合筛选和空结果文件，核对 Markdown 中的标题、正文、来源、标签和记录时间，并确认导出前后的 SQLite 记录快照完全一致。脚本不会改动默认数据库。

`smoke_memory_markdown_import.py` 通过真实 CLI 导出并导入 Markdown 归档，再从隔离 SQLite 数据库核对导入内容、标签、来源和时间，同时验证已有记录保持不变及空归档提示；脚本会自动清理临时文件。

`smoke_memory_markdown_restore.py` 通过真实 CLI 在隔离数据库中验证 `export --format markdown` 的全量归档、首次恢复新增、重复恢复跳过，以及正文、标签、记录时间和结构化来源元数据的保留；脚本会自动清理临时文件。

`smoke_memory_source_context.py` 用真实 CLI 在临时 SQLite 数据库中写入两个来源的记录，检查搜索命中项位于同源列表中间或首尾时的标识与顺序，验证仅一条同源记录、无来源或编号不存在时的输出，并核对查询前后数据库中的数据。

`smoke_memory_correction.py` 通过多个独立 CLI 子进程验证更正前后的真实终端输出、当前版本的跨进程持久化、旧正文历史、各版本的来源与元数据，以及无关记录不变；只使用临时 SQLite 数据库并在结束时自动清理。

联系人真实应用冒烟脚本使用虚构联系人和原创沟通笔记，并在临时数据库中检查关联、回顾及持久化流程，不会写入默认个人数据库。

书签导入的真实冒烟检查可运行：

```sh
uv run python scripts/smoke-bookmark-import.py
```

待读清单的真实冒烟检查会通过 CLI 创建并更新记忆，再启动本地网页服务核对详情页、状态筛选和清单 API：

```sh
uv run python scripts/smoke-reading-queue.py
```

项目资料包的真实冒烟检查会在临时 SQLite 数据库中启动 `memory-hub serve`，通过页面、搜索 API 和资料包 API 创建并重开资料包，核对背景、决定、待办、引用顺序、来源快照、用户备注和离线 ZIP；随后移除一条引用并确认源记忆仍然存在。脚本结束时会清理临时数据库和下载文件，不会改动默认数据库。

时间线的月份、标签和关键词组合筛选冒烟检查依赖开发组中的 Python Playwright。复用已有的 Chromium：若不在默认缓存中，可将 `PLAYWRIGHT_BROWSERS_PATH` 设为已有的 Playwright 浏览器缓存目录，或将 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 设为 Chromium 可执行文件路径。

```sh
uv sync --locked --group dev
. .venv/bin/activate
python scripts/smoke_month_tag_navigation.py
```

请勿把真实导出的聊天文件提交到仓库。

## 数据位置与隐私

记录默认写入本机 `${XDG_DATA_HOME:-$HOME/.local/share}/memory-hub/memory.db`。使用 `MEMORY_HUB_DB` 或 `--db PATH` 可切换数据库。上下文卡和导出文件由本地命令生成，写入你指定的本地路径。应用不会主动上传或遥测记忆内容。分享导出文件时，其中包含的所选记忆内容会随文件一同分享；主题导出也可能包含来源网址、文件路径或对话标识，请检查访问权限与云同步设置，并在分享前审阅内容。
