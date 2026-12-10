# 快速收集箱验证记录

日期：2026-12-10

- `PYTHONPATH=src python3 scripts/smoke-inbox.py`：通过。真实启动 `memory-hub serve`，验证文本与链接收集、重新打开后的列表与摘要、编辑并提升为正式记忆、搜索，以及丢弃后返回 404。
- `PYTHONPATH=src pytest -q tests/test_inbox.py`：5 项通过，用时 2.11 秒。pytest 输出既有的 `pytest-asyncio` fixture loop scope 弃用警告。
- `UV_HTTP_TIMEOUT=120 uv run --project . pytest -q tests/test_inbox_api.py`：2 项通过，用时 112.62 秒。覆盖 HTTP 流程及真实 stdio MCP 收集、整理与提升流程。
- 首次使用 `uv run` 执行 smoke 时，`pydantic-core` 下载超过默认网络超时。改用系统 Python 重跑 smoke 通过，API 测试将 `UV_HTTP_TIMEOUT` 设为 120 秒后通过。
- 首次全目录机密扫描的 5 条命中均位于本轮生成的 `.venv` 依赖源码中的密钥类型/参数标识符，没有命中仓库业务文件。将临时环境移出工作树后重跑指定扫描。

机密扫描：`gitleaks detect --source . --no-git --redact --no-banner` 通过，耗时 10.1 秒，`no leaks found`。
