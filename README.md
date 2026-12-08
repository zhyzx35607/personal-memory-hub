# 个人记忆库

这是一个本地优先的个人记忆库。它把笔记、收件箱条目和自己导出的 ChatGPT 对话保存在本机 SQLite 数据库中，并通过全文搜索、浏览器页面、命令行和 MCP 提供统一的回看入口。数据不会自动上传。

## 功能亮点

- 搜索笔记、收件箱和导入的对话，可按标签、人物、项目和日期筛选。
- 导入浏览器书签 HTML，按标题和文件夹路径搜索，补写个人备注并打开原网页。
- 浏览时间线、人物页、项目简报和原始记忆详情。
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

可直接导入浏览器导出的 Netscape 书签 HTML 文件。先预览标题、网址和文件夹层级，确认后再保存：

```sh
memory-hub import-bookmarks preview ./bookmarks.html
memory-hub import-bookmarks apply ./bookmarks.html
```

浏览器页面也支持上传：运行 `memory-hub serve`，打开“导入书签”，选择导出的 HTML 文件并检查预览，再执行导入。导入结果会分别显示新增和已存在的数量；相同网址不会重复生成记忆。搜索页可用文件夹路径筛选，书签详情页可补写个人备注并打开原网页。首版只保存书签标题、网址和文件夹路径，不抓取网页正文，也不需要浏览器扩展。

仓库中的原创示例包含中文目录、多层级文件夹和重复网址，可用于检查预览与重复处理：

```sh
memory-hub import-bookmarks preview examples/bookmark_import/bookmarks.html
memory-hub import-bookmarks apply examples/bookmark_import/bookmarks.html
memory-hub search "Python 3 官方文档" --folder "学习资料"
```

启动 `memory-hub serve` 后，按“导入书签 → 按标题搜索 → 按文件夹筛选 → 打开详情补写备注 → 打开原网页”检查完整流程。重复导入同一文件时，新增数量应为 0，原备注会保留。

## 联系人沟通记忆

联系人页把与某个人相关的已有记忆、自己写下的会谈记录和待聊话题集中在一起。关联操作只保存已有记忆编号，不复制或改写原文；每条关联记忆都能返回原始详情页查看上下文。姓名、别名和内容都由用户手动维护，应用不会推断敏感关系，也不会自动创建提醒或复习卡。

启动浏览器应用后，点击导航中的“联系人”进入联系人列表。创建联系人时填写姓名、可选的显示名称和逗号分隔的别名；打开联系人页可编辑这些信息和备注。要添加沟通背景，在联系人页搜索已有记忆并手动关联。关联内容按时间展示，点击“打开来源记忆”可回到原记忆详情。

见面前可在联系人页手动添加待聊话题；聊过后将对应话题标记为已聊。页面提供可复制的交流前回顾单，汇总联系人备注、关联记忆原文和未完成的话题，便于快速准备。会谈后可补充自己的沟通记录，再按需关联当次讨论对应的原记忆。

也可用命令行创建联系人、别名并按已有记忆编号关联：

```sh
memory-hub add "和林澄讨论了展览场地的开放时间" --tag 沟通
memory-hub people add "林澄" --alias 小澄
memory-hub people link <联系人编号> <记忆编号>
memory-hub people show <联系人编号>
```

浏览器页面还支持联系人备注、话题管理和复制回顾单。命令行通过 `memory-hub people --help` 查看可用操作。

## 收件箱和项目

先把想法放入收件箱，再决定是否提升为可搜索记忆：

```sh
memory-hub capture "决定新的备份策略" --tag 工作
memory-hub review --date today
memory-hub review --date today --promote <收件箱编号>
```

Markdown 文件或目录也可以导入，每个文件成为一条记忆。YAML frontmatter 可提供标题和标签：

```sh
memory-hub import-markdown ./notes/
memory-hub project create "网站发布"
memory-hub project link "网站发布" <记录编号> --kind decision
memory-hub project brief "网站发布" --format markdown --out launch.md
```

## 浏览器、API 与 MCP

`memory-hub serve` 会启动本地浏览器页面和 JSON API。搜索页、时间线、人物页、项目页、收件箱、今日复习和 `/records/<编号>` 详情页共用同一 SQLite 数据库。详情页可按顺序查看导入对话的消息及其来源信息。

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
python scripts/smoke_review_cards.py
uv run python scripts/smoke-contact-context.py
```

联系人真实应用冒烟脚本使用虚构联系人和原创沟通笔记，并在临时数据库中检查关联、回顾及持久化流程，不会写入默认个人数据库。

书签导入的真实冒烟检查可运行：

```sh
uv run python scripts/smoke-bookmark-import.py
```

本轮验证结果：CLI 和浏览器页面预览均显示 5 条书签及中文多层目录；首次导入新增 3 条、已存在 2 条，重复导入新增 0 条、已存在 5 条。关键词“Python”和文件夹“学习资料/网页开发”分别命中 1 条和 2 条，组合筛选命中 1 条；备注保存、停止服务后重启读取均通过。真实浏览器点击原网址打开 `https://docs.python.org/3/` 返回 HTTP 200，页面标题为 `Python 3.15.2 documentation`。

请勿把真实导出的聊天文件提交到仓库。

## 数据位置与隐私

记录默认写入本机 `${XDG_DATA_HOME:-~/.local/share}/memory-hub/memory.db`。使用 `MEMORY_HUB_DB` 或 `--db PATH` 可切换数据库。应用不会主动上传或遥测记忆内容。
