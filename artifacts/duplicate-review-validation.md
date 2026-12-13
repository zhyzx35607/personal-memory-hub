# 相似记忆审阅真实网页端到端验证

使用临时 SQLite、本地真实 `memory-hub serve` 服务和 Chromium；脚本通过浏览器打开网页、点击界面控件并经首页表单搜索，不使用 mock 请求或内部函数代替网页交互。

执行命令：

```sh
PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/root/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome /tmp/captioncut-ci-round2/venv/bin/python scripts/smoke-duplicate-review.py
```

完整成功输出：

```text
相似记忆审阅真实网页端到端烟雾验证：
- 临时 SQLite：创建 4 条相近记忆；合并组 #1/#2，分别保留组 #3/#4。
- Chromium 打开 /duplicates：网页显示两组候选，逐条核对四份完整原文、相似片段和来源网址。
- 网页筛选：使用搜索框和标签框分别筛选后均只显示目标候选，再恢复全部两组。
- Chromium 点击“分别保留这些条目”：该组退出待审列表；经首页搜索表单复搜，两条原文均仍可检索且未改写。
- Chromium 点击“确认合并”：网页展示最终正文和两条原始来源，包含两份原文标题及来源网址。
- Chromium 经首页搜索表单重新检索：仅返回合并后的 #1；API 独立核对两份来源原文、来源网址及标签均保留。
- 浏览器诊断：console.error=0，pageerror=0，HTTP errors=0。
- 通过：Chromium 实际操作真实 memory-hub serve 网页，无 mock；临时 SQLite 已清理。
```
