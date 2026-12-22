# 多标签导出样例

从仓库根目录运行以下命令，生成 Markdown 和 JSON 样例文件：

```sh
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/memory-hub-tagged-export-env" uv run --locked --group dev python examples/tagged_export/prepare.py
```

脚本通过真实 CLI 在临时 SQLite 数据库中创建三条虚构记忆，其中只有一条同时带有“项目”和“发布”标签。它用重复的 `--tag` 导出这条匹配记录，并在生成后检查 Markdown 和 JSON 内容。数据库会随脚本退出清理，导出文件保存在 `examples/tagged_export/output/`。

- `project-release-memories.md`
- `project-release-memories.json`

可用 `--output-dir` 指定其他输出目录。相对路径按运行命令时的当前工作目录解析。

```sh
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/memory-hub-tagged-export-env" uv run --locked --group dev python examples/tagged_export/prepare.py --output-dir /tmp/memory-hub-tagged-export
```
