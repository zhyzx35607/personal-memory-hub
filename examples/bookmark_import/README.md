# 浏览器书签导入示例

`bookmarks.html` 是项目原创的 Netscape 格式书签文件，目录和标题为示例内容，网址指向公开页面。文件含 5 条书签和 3 个不同网址，覆盖中文目录、多级目录及跨目录重复网址。预览应显示 1 组重复网址、多出 2 条重复收藏。相同网址会归并到同一条记忆，同时保留各处的标题和文件夹路径。

## 预览与导入

安装项目后，在仓库根目录运行：

```sh
: "${TMPDIR:?请先将 TMPDIR 设置为可写的临时目录}"
bookmark_db="$TMPDIR/bookmark-demo.sqlite3"
memory-hub --db "$bookmark_db" import-bookmarks preview examples/bookmark_import/bookmarks.html
memory-hub --db "$bookmark_db" import-bookmarks apply examples/bookmark_import/bookmarks.html
```

预览会列出不同网址数、重复网址组数、多出的重复收藏数、条目及文件夹层级，不写入数据库。首次导入预期新增 3 条、已存在 2 条。重复导入同一文件时预期新增 0 条、已存在 5 条。

再次导入可核对已存在数量，随后按标题和完整文件夹路径搜索：

```sh
: "${TMPDIR:?请先将 TMPDIR 设置为可写的临时目录}"
bookmark_db="$TMPDIR/bookmark-demo.sqlite3"
memory-hub --db "$bookmark_db" import-bookmarks apply examples/bookmark_import/bookmarks.html
memory-hub --db "$bookmark_db" search Python --folder '学习资料/网页开发'
memory-hub --db "$bookmark_db" search MDN --folder '学习资料/网页开发'
```

## 浏览器页面

启动本地页面后，在“导入浏览器书签”区域选择 `bookmarks.html`，先预览再确认导入：

```sh
: "${TMPDIR:?请先将 TMPDIR 设置为可写的临时目录}"
bookmark_db="$TMPDIR/bookmark-demo.sqlite3"
memory-hub --db "$bookmark_db" serve
```

打开 `http://127.0.0.1:8000`，搜索 `MDN` 并按 `学习资料/网页开发` 筛选。打开搜索结果详情可补写个人备注，并通过“打开原网页”访问书签网址。再次导入不会覆盖备注。

要运行 CLI 与真实服务 HTTP 接口的冒烟检查，在仓库根目录运行：

```sh
uv run python scripts/smoke-bookmark-import.py
```

脚本先用临时数据库检查 CLI：预览 5 条书签（3 个不同网址、1 组重复网址、多出 2 条重复收藏），首次全量导入新增 3 条、已有 2 条，再次全量导入新增 0 条、已有 5 条。随后脚本启动真实服务并通过 HTTP 接口检查：选择“学习资料/网页开发”目录中的两条书签，新增 2 条；再选择全部书签并跳过已有链接，新增 1 条、跳过 4 条。它还检查搜索、详情备注、原网址链接，以及重启后备注、目录和 3 条书签记忆仍然存在。此脚本调用服务的 HTTP 接口，不自动操作浏览器。

要额外验证真实 Chromium 页面交互（首页选择文件、预览中文标题和嵌套目录、切换文件夹与条目选择、确认导入、按标题与目录搜索、点击原网址，以及服务重启后的重复链接处理），需安装项目开发依赖，并确保 Playwright 可找到已安装的 Chromium。设置 `PLAYWRIGHT_BROWSERS_PATH` 指向现有浏览器缓存；若 Playwright 与缓存中的 Chromium 版本不匹配，可将 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指向缓存中的 Chromium 可执行文件。流程不下载或复制浏览器文件。首次导入含 5 条书签、3 个不同链接的样例，结果为新增 3 条、合并同批重复收藏 2 条、跳过已有 0 条；脚本核对中文标题、原始链接以及嵌套文件夹路径。服务重启后再次选择全部 5 条并确认导入，结果为新增 0 条、已有/跳过 5 条，记忆库仍只有 3 条书签记录；再重启后确认标题、原始链接、目录和搜索均可用。测试会在 Chromium 中打开原网址，但由本地测试路由拦截外部请求。此流程不保存备注，数据库及其他临时文件写入 `$TMPDIR`：

```sh
: "${TMPDIR:?请先将 TMPDIR 设置为可写的临时目录}"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
# 缓存版本与当前 Playwright 不匹配时，可取消注释并指定已有 Chromium 可执行文件。
# export PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH="$(find "$PLAYWRIGHT_BROWSERS_PATH" -path '*/chrome-linux64/chrome' -type f -print -quit)"
uv run python scripts/smoke-bookmark-browser.py
```

更完整的功能说明见仓库根目录的[中文主 README](../../README.md#导入浏览器书签)。
