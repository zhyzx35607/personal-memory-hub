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

旧冒烟验证了真实服务中的写入、搜索、详情和 JSON 导出，但未验证服务进程重启后的持久化。调整后，脚本停止服务并用同一临时 SQLite 文件重新启动，再验证搜索结果和详情；这是区分磁盘持久化与仅存于进程内状态所必需的恢复检查。调整后的冒烟通过，无需退回前置修复单。

当前代码提交 `912ad32b16f8b18f75cf26216ce0417ef1dc138a` 上的冒烟命令及结果：

```text
$ PYTHONPATH=src python3 scripts/smoke_memory_recovery.py
已通过真实 Web API 验证写入、检索、详情、JSON 导出，以及重启服务后的持久化读取。
退出码：0
```

另以真实服务完成单条记忆的启动、写入、检索、读取、重启及持久化读取复核（本轮进程实际使用临时数据库，验收后由临时目录清理）：

```text
$ PYTHONPATH=src python3 -m memory_hub serve --host 127.0.0.1 --port 58329 --db /tmp/memory-hub-final-acceptance.Ty5lNb/memories.sqlite3 >/tmp/memory-hub-final-acceptance.Ty5lNb/server.log 2>&1 &
启动健康检查：HTTP 200，curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}\n' -X POST http://127.0.0.1:58329/api/inbox -H 'Content-Type: application/json' -d '{"content":"最终提交记忆持久化验收正文"}'
响应编号 1，HTTP 201；curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}\n' -X POST http://127.0.0.1:58329/api/inbox/1/promote -H 'Content-Type: application/json' -d '{"title":"最终提交记忆持久化验收","tags":["验收","持久化"]}'
响应标题“最终提交记忆持久化验收”，正文匹配，HTTP 200；curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}\n' 'http://127.0.0.1:58329/api/search?q=%E6%8C%81%E4%B9%85%E5%8C%96&tag=%E9%AA%8C%E6%94%B6&limit=10'
搜索返回编号 1、标题及标签匹配，HTTP 200；curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}\n' http://127.0.0.1:58329/api/records/1
返回编号 1、标题“最终提交记忆持久化验收”及正文“最终提交记忆持久化验收正文”，HTTP 200；curl 退出码 0
服务以 SIGTERM 停止，预期退出码 143；同一 serve 命令、端口和 SQLite 文件重启后健康检查 HTTP 200
$ curl -sS -w '\nHTTP_STATUS=%{http_code}\n' http://127.0.0.1:58329/api/records/1
重启后仍返回同一编号、标题、正文及标签，HTTP 200；curl 退出码 0
整段手工 API 演练退出码：0
```

## 必需检查

工作流必需命令原样执行：`uv sync --locked --group dev`、`uv run ruff check .`、`uv run pytest`。本地三条命令均因 PyPI 代理证书链 `TemporaryPyPICARoot` 不受信任、无法下载 `playwright==1.66.0` 而退出 `2`；未关闭 TLS 校验，也未将这些结果记作通过。`912ad32b16f8b18f75cf26216ce0417ef1dc138a` 的 GitHub Actions push run `49527049274`（run #152）及 `test` job `152481230885` 均为 `completed / success`；必需步骤 `uv sync --locked --group dev`、`uv run ruff check .`、`uv run pytest` 均为 `success`。不以 API 限流信息代替检查结果。

机密扫描命令 `gitleaks detect --source . --no-git --redact --no-banner`：`no leaks found`，退出码 `0`。
