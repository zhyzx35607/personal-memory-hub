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

代码验收提交 `8ffd3d1fb47af53457063db8a7311311ec214b6e` 上复跑冒烟：

```text
$ PYTHONPATH=src python3 scripts/smoke_memory_recovery.py
已通过真实 Web API 验证写入、检索、详情、JSON 导出，以及重启服务后的持久化读取。
退出码：0
```

另在同一代码提交上以真实服务完成单条记忆的启动、写入、检索、读取、重启及持久化读取复核。命令使用临时 SQLite 数据库 `/tmp/memory-hub-final-acceptance.lTbM5n/memories.sqlite3`、端口 `44231`，临时目录已逐项清理：

```text
$ PYTHONPATH=src python3 -m memory_hub serve --host 127.0.0.1 --port 44231 --db /tmp/memory-hub-final-acceptance.lTbM5n/memories.sqlite3 >/tmp/memory-hub-final-acceptance.lTbM5n/server.log 2>&1 &
$ curl --silent --fail http://127.0.0.1:44231/
启动健康检查：HTTP 200，退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}' -X POST http://127.0.0.1:44231/api/inbox -H 'Content-Type: application/json' -d '{"content":"最终提交记忆持久化验收正文"}'
响应编号 1、状态 open，HTTP 201；curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}' -X POST http://127.0.0.1:44231/api/inbox/1/promote -H 'Content-Type: application/json' -d '{"title":"最终提交记忆持久化验收","tags":["验收","持久化"]}'
响应编号 1、标题和正文匹配、标签为“验收”“持久化”，HTTP 200；curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}' -G http://127.0.0.1:44231/api/search --data-urlencode 'q=持久化' --data-urlencode 'tag=验收' --data-urlencode 'limit=10'
搜索返回编号 1、标题和正文匹配，HTTP 200；curl 退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}' http://127.0.0.1:44231/api/records/1
返回编号 1、标题“最终提交记忆持久化验收”、正文“最终提交记忆持久化验收正文”及两个标签，HTTP 200；curl 退出码 0
首次服务 SIGTERM 退出码 143；使用相同 serve 命令、端口及 SQLite 文件重新启动，启动检查 HTTP 200、退出码 0
$ curl -sS -w '\nHTTP_STATUS=%{http_code}' http://127.0.0.1:44231/api/records/1
重启后返回相同编号、标题、正文及标签，HTTP 200；curl 退出码 0
整段手工 API 演练退出码：0
```

## 必需检查

代码验收提交 `8ffd3d1fb47af53457063db8a7311311ec214b6e` 的 GitHub Actions push run #154 / `49529383768` / job `152489374824` 与 PR synchronize run #155 / `49529396611` / job `152489418181` 均为 `completed / success`，页面均绑定提交 `8ffd3d1`。工作流全部必需步骤均为 `success`：`uv sync --locked --group dev`、`uv run ruff check .`、`uv run pytest`。本地也原样重跑这三条命令，但均因 PyPI 代理证书 `UnknownIssuer` 失败、退出码 `2`：依赖同步下载 `pydantic-settings==2.16.4` 失败，Ruff 命令下载 `pyyaml==6.0.4` 失败，pytest 命令下载 `cryptography==51.0.0` 失败。未关闭 TLS 校验，未将本地失败记作通过。CI 通过结果以绑定提交的 Actions run/job 为准，不以 API 限流信息代替检查结果。

机密扫描命令 `gitleaks detect --source . --no-git --redact --no-banner`：`no leaks found`，退出码 `0`。
