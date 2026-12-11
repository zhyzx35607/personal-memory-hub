# Markdown 知识包导出验证

验证日期：2026-12-09

验证使用临时 SQLite 数据库和仓库内虚构演示记忆，不读取宿主机个人记忆库，也不将生成文件写入仓库。

- **命令行：** 使用 `export-markdown 1 2` 导出两条选中记忆，并分别添加本次导出备注。生成的 Markdown 通过 11 项内容核对，包含知识包标题、两条记忆标题、标签、备注、原始链接（含查询参数）和正文。
- **网页：** 通过本地 HTTP 服务向 `/api/markdown-bundle` 提交两条记忆编号及个人备注。下载响应通过 Markdown 内容类型、文件名、知识包和记忆标题、标签、备注、正文及原始链接核对。此路径由 `tests/test_markdown_bundle_web.py::test_search_selected_memories_download_as_markdown_bundle` 覆盖。

真实 CLI 冒烟流程可运行 `python3 scripts/smoke-markdown-bundle.py`；脚本会复制演示记忆库，在副本上搜索、导出并检查生成文件。
