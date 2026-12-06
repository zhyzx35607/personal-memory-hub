# Personal Memory Hub

Personal Memory Hub 是一个本地优先的个人记忆库。它把笔记、收件箱条目和自己导出的 ChatGPT 对话保存在本机 SQLite 数据库中，并通过全文搜索、浏览器页面、命令行和 MCP 提供统一的回看入口。数据不会自动上传。

## 功能亮点

- 使用 SQLite FTS5 搜索笔记、收件箱和导入的对话，可按标签、人物、项目与日期筛选。
- 导入 ChatGPT 的 `conversations.json`：保留会话标题、角色、消息时间和原始会话标识；对话分支可在导入前选择。
- 搜索结果带标题、角色、时间和打开完整上下文的链接。没有文本的附件消息只标记“包含附件”，不会猜测附件内容。
- 浏览器详情页按消息顺序阅读；支持时间线、人物页、项目简报、收件箱和可导出的上下文包。
- 所有数据和示例均为本地文件；仓库中的示例对话完全由项目编写，不包含真实聊天记录。

## 安装与一键运行

需要 Python 3.10 或更高版本。使用 uv 安装命令：

```sh
uv tool install git+https://github.com/zhyzx35607/personal-memory-hub.git
memory-hub --help
```

在源码目录中也可以直接运行：

```sh
uv sync --dev
uv run memory-hub demo
```

`demo` 使用临时 SQLite 数据库演示新增、搜索、修改和删除，不会触碰你的个人数据库。

## 基本使用

```sh
memory-hub add "暂存环境发布窗口是周二 10 点" --tag 工作
memory-hub search "发布窗口"
memory-hub show <记录编号>
memory-hub edit <记录编号> "暂存环境发布窗口改为周二 11 点"
memory-hub delete <记录编号>
```

搜索支持 `--tag`、`--person`、`--project`、`--after YYYY-MM-DD`、`--before YYYY-MM-DD` 和 `--timeline`；加 `--json` 可获得机器可读结果。`--db PATH` 可为单次命令选择数据库，默认位置是 `${XDG_DATA_HOME:-~/.local/share}/memory-hub/memory.db`，也可以设置 `MEMORY_HUB_DB`。

## 导入自己的 ChatGPT 对话

在 ChatGPT 的数据控制中导出数据，找到其中的 `conversations.json`，然后先预览会话数量、标题和可用分支：

```sh
memory-hub import-chatgpt ./conversations.json --preview
```

确认后导入当前分支上的文本消息。命令会逐个保存会话，记录原始会话标识，并显示导入数量；再次导入时可跳过已经存在的会话：

```sh
memory-hub import-chatgpt ./conversations.json --apply
memory-hub import-chatgpt ./conversations.json --skip-existing
```

如果预览显示多个分支，可以用 `--branch 会话ID=分支ID` 选择指定路径；也可以用 `--conversation 会话ID` 只导入选中的会话。命令的完整选项以 `memory-hub import-chatgpt --help` 为准。导入完成后，使用普通搜索即可查找原句，再用结果中的详情链接按顺序阅读完整上下文：

```sh
memory-hub search "你记得的原句"
memory-hub show <搜索结果中的记录编号>
```

仓库附带完全自写的微型导出文件，可在不接触真实聊天记录的情况下走一遍流程：

```sh
memory-hub import-chatgpt examples/conversation_import/conversations.json --preview
memory-hub import-chatgpt examples/conversation_import/conversations.json --apply
memory-hub search "ORCHID4917"
```

更多字段说明和 ChatGPT 分支结构见[对话导入格式说明](examples/CONVERSATION_IMPORT.md)。仓库中的 `examples/conversations.jsonl` 也演示了规范化 JSONL；它只包含虚构内容。

## 收件箱与每日复习

先把想法放入收件箱，再决定是否提升为可搜索记忆：

```sh
memory-hub capture "决定新的备份策略" --tag 工作
memory-hub review --date today
memory-hub review --date today --promote <收件箱编号>
```

文本、网址和标准输入都可以捕获；`--source` 与 `--source-url` 用于保留来源。浏览器的 `/inbox`、JSON API 和 MCP 也提供同样的收件箱操作。

## Markdown 导入、人物和项目

Markdown 文件或目录可一次性导入，每个文件成为一条记忆；YAML frontmatter 可提供标题和标签：

```sh
memory-hub import-markdown ./notes/
```

人物页保存别名、关联记忆、会议笔记和待办事项；项目把决定、问题和下一步聚合成简报：

```sh
memory-hub people add "Ada Lovelace" --alias Ada
memory-hub project create "网站发布"
memory-hub project link "网站发布" <记录编号> --kind decision
memory-hub project brief "网站发布" --format markdown --out launch.md
```

## 浏览器、API 与 MCP

启动本地浏览器和 JSON API：

```sh
memory-hub serve
```

默认监听 `http://127.0.0.1:8000`。搜索页、时间线、人物页、项目页和 `/records/<编号>` 详情页共享同一个本地数据库。详情页展示导入对话的标题、会话标识、角色、时间、附件标记及消息顺序。

MCP 客户端可通过标准输入启动：

```sh
uv run memory-hub mcp
```

它提供 `remember`、`search`、`timeline`、`get`、`forget`、收件箱、人物、项目和上下文包工具。需要使用其他数据库时，在 MCP 配置的 `env` 中设置 `MEMORY_HUB_DB`。

## 上下文包

上下文包把选中的记忆整理成可编辑的 Markdown 简报，原记录保持不变：

```sh
memory-hub --db ./memory.db context-pack save "网站发布" \
  --memory-id 12 --memory-id 18 --word-target 350 \
  --background "准备公开发布。"
memory-hub --db ./memory.db context-pack show "网站发布"
memory-hub --db ./memory.db context-pack export "网站发布" --out launch-context.md
```

浏览器的 **上下文包** 页面和 MCP 的 `context_packs_list()`、`context_pack(pack_id_or_name)` 使用同一份数据。

## 开发与验证

```sh
uv sync --dev
uv run ruff check
uv run pytest
```

针对对话导入的精简端到端检查会真实执行预览、导入、搜索、详情和分支选择：

```sh
uv run pytest tests/test_conversation_import.py
```

也可以用仓库自写示例手工检查重复导入：第一次导入两个会话，再次运行并选择跳过已有会话，数据库中的数量不会增加。请勿把真实导出的聊天文件提交到仓库。

## 数据位置与隐私

所有记录默认写入本机 `${XDG_DATA_HOME:-~/.local/share}/memory-hub/memory.db`。设置 `MEMORY_HUB_DB` 或传入 `--db PATH` 即可切换数据库。应用不会主动收集、上传或遥测你的聊天内容；示例文件只含虚构文本。
