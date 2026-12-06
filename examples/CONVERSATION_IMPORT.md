# 对话导入格式说明

`memory-hub import-chatgpt FILE --preview` 会列出导出文件中的会话数量、标题、消息预览和可用分支。确认后运行 `memory-hub import-chatgpt FILE --apply` 导入；重复使用 `--conversation 会话ID` 可只选择部分会话，重复使用 `--branch 会话ID=分支ID` 可为某个会话选择分支。再次导入时加 `--skip-existing` 会跳过已经按来源会话标识保存的记录。

仓库中的示例文件完全由项目编写，不含真实聊天记录：

```sh
memory-hub import-chatgpt examples/conversation_import/conversations.json --preview
memory-hub import-chatgpt examples/conversation_import/conversations.json --apply
memory-hub import-chatgpt examples/conversation_import/conversations.json --skip-existing --json
```

## ChatGPT 导出文件

从 ChatGPT 导出的 `conversations.json` 通常是一个数组，每个元素有 `id`、`title`、`create_time`、`current_node` 和 `mapping`。`mapping` 是消息节点图：节点的 `parent` 指向上一个节点，`children` 列出后续节点。导入器沿着当前节点对应的路径读取消息；存在多个叶节点时，预览会显示每条完整路径的分支编号。

命令保留会话标题、来源会话标识、角色、消息顺序和可解析的时间。消息内容只读取导出文件中的文字；只有附件而没有文字的节点会显示附件存在，不会根据文件指针猜测内容。

## 规范化 JSONL

每个非空行也可以是一个会话对象。`id` 和 `title` 标识会话，`messages` 是按顺序排列的数组。每条消息使用 `role`、`content`，并可选 `create_time`：

```jsonl
{"id":"planning","title":"花园规划","messages":[{"role":"user","content":"四月种罗勒。","create_time":"2025-02-03T09:15:00Z"},{"role":"assistant","content":"记得定期浇水。"}]}
```

规范化格式会保留 Unicode、角色、消息顺序和可用时间。没有时间的消息会保持未设置状态。旧版 `memory-hub import-chat preview/apply FILE` 仍可用于规范化 JSONL 或 ChatGPT 文件。
