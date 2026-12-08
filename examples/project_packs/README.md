# 项目资料包原创记忆示例

本目录提供三条为本项目编写的虚构记忆，可用于体验按关键词搜索、加入项目资料包和整理交接内容。它们不含真实个人或真实聊天记录。

使用临时数据库导入示例：

```sh
export MEMORY_HUB_DB="$(mktemp -u).sqlite3"
memory-hub import-markdown examples/project_packs/memories/
memory-hub search "河岸步道" --json
memory-hub search "首版范围" --json
memory-hub search "发布前待办" --json
```

三条记忆都带有 `城市步道地图` 标签，正文分别提供项目背景、范围决定和发布前待办。导入后，记忆编号、记录日期和正文由本地数据库保存；可在浏览器搜索页通过标题或正文搜索，再将所需记忆加入资料包。导入记忆不会自动创建或修改项目资料包。
