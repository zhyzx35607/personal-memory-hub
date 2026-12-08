# 浏览器书签导入示例

`bookmarks.html` 是项目原创的 Netscape 格式书签文件，全部使用虚构整理目录和公开示例网址。文件含 5 个书签条目、3 个不同网址，覆盖中文目录、多级子目录和跨目录重复网址，可用于检查文件夹路径与重复计数。

先预览文件夹层级与条目，再导入：

```sh
memory-hub import-bookmarks preview examples/bookmark_import/bookmarks.html
memory-hub import-bookmarks apply examples/bookmark_import/bookmarks.html
```

首次导入时，重复网址合并到同一条记忆；再次导入可核对新增数为 0、已存在数准确，并确认已保存的个人备注仍在。浏览器页面流程和完整功能说明见仓库根目录 [`README.md`](../../README.md#导入浏览器书签)。
