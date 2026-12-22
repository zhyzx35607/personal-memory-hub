# 按人物或项目查看记忆时间线

`search --timeline` 可以把关联到同一人物或项目的记忆按日期从新到旧排列，并保留每条记录的来源。查询只读，不会修改原始记忆。

下面使用虚构人物“林予安”、虚构项目“青栎项目”和保留示例域名 `example.test` 演示：

```sh
memory-hub search "" --person "林予安" --timeline
memory-hub search "" --project "青栎项目" --timeline
```

人物查询的示例结果：

```text
2026-04-12
#2  2026-04-12 09:45 UTC
标题：更新访谈结论
人物：林予安
来源文件：访谈纪要.md
访谈后将交付日期调整为周五。

2026-04-10
#1  2026-04-10 08:30 UTC
标题：确定访谈安排
人物：林予安
原始来源：https://example.test/notes/interview-plan
来源网址：https://example.test/notes/interview-plan
林予安确认周四上午参加需求访谈。
```

项目查询会返回关联到“青栎项目”的记录，并同样显示日期、正文和网址或文件来源。可加 `--json` 获取 `count` 与按日期分组的 `groups`；每条结果保留 `created_at`、`source_url`、`source_file` 等原始字段。

没有匹配记录时，文本输出会明确提示：

```text
没有找到符合当前搜索条件的记忆。
```
