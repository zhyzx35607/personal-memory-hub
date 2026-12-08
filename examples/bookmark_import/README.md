# 浏览器书签导入示例

`bookmarks.html` 是一份原创 Netscape 书签 HTML 示例。它包含中文目录、多层级目录、多个网页以及指向同一网址的两条书签，便于检查预览和重复导入行为。示例网址均为公开文档站点，不包含个人资料。

先预览文件中的标题、网址和文件夹路径，再导入：

```sh
memory-hub bookmark-import examples/bookmark_import/bookmarks.html --preview
memory-hub bookmark-import examples/bookmark_import/bookmarks.html
```

在预览中确认目录层级和条目后再执行导入。也可运行 `memory-hub serve`，从浏览器页面上传同一文件并在导入前查看预览。导入完成后，在搜索页查找“Python 教程”，并用“学习资料/开发文档/Python”筛选文件夹；打开记录详情可添加备注并访问原网址。

重复运行导入命令可验证已存在条目的统计；再次导入不会复制已保存的书签，也不会覆盖详情中后来添加的个人备注。
