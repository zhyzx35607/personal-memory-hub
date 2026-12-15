# Ruff 红灯恢复验收记录

## 前置修复验收

前置修复提交 `881105847fbc2c5db50b0734a15e3406b9ce256a` 已由 GitHub Actions 验收通过；其后提交 `3cf31827731ca37fd79a7e9aa4f3ecc66abb0c10` 的 push run `49521141896` 与 PR run `49521151505` 也均为 `completed / success`。两轮检查都通过 `.github/workflows/ci.yml` 中的依赖同步、Ruff 和 pytest 步骤。

## 原始七处错误及修复

1. `src/memory_hub/export/__init__.py`：`export_memories()` 重复声明 `person`，删除重复形参。
2. 同处：重复声明 `project`，删除重复形参。
3. 同处：重复声明 `folder`，删除重复形参。
4. `src/memory_hub/cli.py`：导出调用重复传入 `person`，删除重复关键字实参。
5. 同处：重复传入 `project`，删除重复关键字实参。
6. 同处：重复传入 `folder`，删除重复关键字实参。
7. `tests/test_memory_export.py`：删除未使用的 `asyncio` 导入。

以上七项由 `881105847fbc2c5db50b0734a15e3406b9ce256a` 修复。

## 冒烟调整及实际验证

旧冒烟验证了真实服务中的写入、搜索、详情和 JSON 导出，但未验证服务进程重启后的持久化。调整后，脚本停止服务并用同一临时 SQLite 文件重新启动，再验证搜索结果和详情；这是区分磁盘持久化与仅存于进程内状态所必需的恢复检查。冒烟通过，无需退回前置修复单。

最终提交树上的冒烟命令及结果：

```text
$ PYTHONPATH=src python3 scripts/smoke_memory_recovery.py
已通过真实 Web API 验证写入、检索、详情、JSON 导出，以及重启服务后的持久化读取。
退出码：0
```

另以真实服务执行写入/读取复核。服务启动命令为 `python3 -m memory_hub serve --host 127.0.0.1 --port <临时端口> --db <临时目录>/memory.sqlite3`；启动页返回 HTTP 200。`POST /api/inbox` 写入内容后返回 HTTP 201、编号 `1`；`POST /api/inbox/1/promote` 整理为标题“最终提交记忆恢复验收”后返回 HTTP 200。`GET /api/search?q=记忆&tag=持久化&limit=10` 和 `GET /api/records/1` 均返回 HTTP 200，内容及标签匹配。停止服务（预期由 SIGTERM 结束，子进程码 `-15`）后用相同命令和数据库重启，`GET /api/records/1` 仍返回同一记忆及 HTTP 200；演练命令退出码 `0`。

## 必需检查

工作流必需命令原样执行：`uv sync --locked --group dev`、`uv run ruff check .`、`uv run pytest`。本地三条命令均因 PyPI 代理证书链 `TemporaryPyPICARoot` 不受信任而退出 `2`（同步和 Ruff 阶段下载 `playwright==1.66.0` 失败；pytest 阶段下载 `httpx-sse==0.4.3` 失败）；未关闭 TLS 校验，也未将这些结果记作通过。对应提交的 GitHub Actions `test` 工作流结果见提交验收结论，不以 API 限流信息代替检查结果。

机密扫描命令 `gitleaks detect --source . --no-git --redact --no-banner`：`no leaks found`，退出码 `0`。
