# 个人记忆库

这是一个本地优先的个人记忆库。它把笔记、收件箱条目和自己导出的 ChatGPT 对话保存在本机 SQLite 数据库中，并通过全文搜索、浏览器页面、命令行和 MCP 提供统一的回看入口。数据不会自动上传。

## 功能亮点

- 搜索笔记、收件箱和导入的对话，可按标签、人物、项目和日期筛选。
- 浏览时间线、人物页、项目简报和原始记忆详情。
- 为联系人维护姓名、别名和备注，手动关联已有记忆，并在会面前查看带原文出处的沟通回顾。
- 从记忆中选取一段内容，补上问题和答案，创建可回到来源的复习卡。
- 在“今日复习”中翻面作答，查看待复习数量和下次复习日期；无需模型。
- 导入自己导出的 ChatGPT 对话，并保留会话标识、消息角色、时间和分支信息。
- 导入浏览器书签 HTML，保留标题、网址和文件夹路径；可搜索、筛选、备注并打开原网页。
- 管理收件箱、人物笔记、项目和可导出的 Markdown 上下文包。
- 附带的示例均为原创虚构内容，不含真实聊天记录。

新卡会在创建当天进入今日队列。复习卡采用固定间隔：选择“记住了”后，下次复习间隔依次为 1、3、7、14、30 天，此后每隔 30 天复习。选择“再看一次”会重置进度，并安排在次日再次出现。暂停的卡片不会进入到期队列。

## 安装与一键运行

需要 Python 3.10 或更高版本。使用 `uv` 安装命令行工具：

```sh
uv tool install git+https://github.com/zhyzx35607/personal-memory-hub.git
memory-hub --help
```

在源码目录中安装开发依赖并运行交互示例：

```sh
uv sync --dev
uv run memory-hub demo
```

示例会使用临时 SQLite 数据库，不会更改个人数据库。也可以直接启动浏览器页面：

```sh
memory-hub serve
```

默认地址为 `http://127.0.0.1:8000`。

## 基本使用

```sh
memory-hub add "暂存环境发布窗口是周二 10 点" --tag 工作
memory-hub search "发布窗口"
memory-hub show <记录编号>
memory-hub edit <记录编号> "暂存环境发布窗口改为周二 11 点"
memory-hub delete <记录编号>
```

搜索支持 `--tag`、`--person`、`--project`、`--after YYYY-MM-DD`、`--before YYYY-MM-DD` 和 `--timeline`。加上 `--json` 可输出 JSON。通过 `--db PATH` 或 `MEMORY_HUB_DB` 环境变量可以选择数据库。默认数据库位于 `${XDG_DATA_HOME:-~/.local/share}/memory-hub/memory.db`。

## 创建与复习卡片

在记忆详情页选中一段原文，填写问题和答案即可创建卡片。复习卡保留原文及来源记忆链接，可在详情页编辑、暂停或删除。打开网页导航中的“今日复习”即可查看到期内容，也可以用命令行查看队列：

```sh
memory-hub cards today
```

演示用的原创记忆和卡片见 [`examples/review_cards/示例.md`](examples/review_cards/示例.md)。执行 `python scripts/smoke_review_cards.py` 可启动真实应用并检查建卡、翻面、评分、数据库持久化及来源链接。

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

## 导入浏览器书签

从浏览器导出书签为 HTML 后，可先查看条目和文件夹路径预览，再执行导入。系统识别常见浏览器使用的 Netscape 书签 HTML 格式，不会抓取网页正文，也不需要安装浏览器扩展。

```sh
memory-hub bookmark-import ./bookmarks.html --preview
memory-hub bookmark-import ./bookmarks.html
```

也可以在 `memory-hub serve` 打开的页面上传文件、检查预览并确认导入。导入后，在搜索页按标题或网址关键词查找，并按原文件夹筛选；命令行搜索也支持 `--folder`：

```sh
memory-hub search "Python 教程" --folder "学习资料/开发文档/Python"
```

打开记录详情可补写个人备注，或直接访问原网址。同一网址会合并为一条记录，同时保留不同标题和文件夹路径。再次导入同一文件时会报告新增与已存在的数量，不会重复增加搜索结果。

仓库附带一份原创示例，含中文文件夹、多个层级和重复网址，可用于预览与重复导入验证：

```sh
memory-hub bookmark-import examples/bookmark_import/bookmarks.html --preview
memory-hub bookmark-import examples/bookmark_import/bookmarks.html
```

示例结构和验证步骤见 [`examples/bookmark_import/README.md`](examples/bookmark_import/README.md)。

## 收件箱、人物和项目

先把想法放入收件箱，再决定是否提升为可搜索记忆：

```sh
memory-hub capture "决定新的备份策略" --tag 工作
memory-hub review --date today
memory-hub review --date today --promote <收件箱编号>
```

Markdown 文件或目录也可以导入，每个文件成为一条记忆。YAML frontmatter 可提供标题和标签：

```sh
memory-hub import-markdown ./notes/
memory-hub people add "Ada Lovelace" --alias Ada
memory-hub project create "网站发布"
memory-hub project link "网站发布" <记录编号> --kind decision
memory-hub project brief "网站发布" --format markdown --out launch.md
```

### 联系人沟通回顾

从网页导航打开“联系人”或访问 `/contacts`，创建联系人并填写常用别名和备注。在联系人页面搜索已有记忆，按需手动关联；关联内容按时间集中展示，并可通过“打开原记忆详情”返回 `/records/<编号>` 查看原文。联系人及其关联均由用户明确创建和维护。

把下一次想聊的话题记在对应联系人的待聊清单里，交流后逐项标记“已聊”。会面前使用“复制回顾单”，即可复制联系人备注、关联记忆原文和未完成话题，快速复习沟通背景。每位联系人的备注、记忆和话题分别保存，话题也不会带提醒日期。

搜索结果和原记忆详情页都提供联系人关联入口。两位虚构联系人及其原创沟通笔记见 [`examples/contact_context/示例.md`](examples/contact_context/示例.md)，可按文档步骤在真实应用中创建、关联、编辑、回顾并验证重启后的保存结果。

## 浏览器、API 与 MCP

`memory-hub serve` 会启动本地浏览器页面和 JSON API。搜索页、时间线、联系人页、人物页、项目页、收件箱、今日复习和 `/records/<编号>` 详情页共用同一 SQLite 数据库。详情页可按顺序查看导入对话的消息及其来源信息。

MCP 客户端可通过标准输入启动：

```sh
memory-hub mcp
```

它提供记忆搜索与读取、收件箱、人物、项目和上下文包工具。需要切换数据库时，可设置 `MEMORY_HUB_DB`。

## 开发与验证

```sh
uv sync --dev
uv run ruff check
uv run pytest
python3 scripts/smoke_review_cards.py
python3 scripts/smoke-contact-context.py
```

请勿把真实导出的聊天文件提交到仓库。

## 数据位置与隐私

记录默认写入本机 `${XDG_DATA_HOME:-~/.local/share}/memory-hub/memory.db`。使用 `MEMORY_HUB_DB` 或 `--db PATH` 可切换数据库。应用不会主动上传或遥测记忆内容。
