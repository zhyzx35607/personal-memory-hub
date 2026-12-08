"""Read Netscape bookmark exports and save them in the existing memory store."""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urlsplit

from memory_hub.store import MemoryStore


class _BookmarkHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._folder_names: list[str] = []
        self._folder_depths: list[int] = []
        self._dl_depth = 0
        self._pending_folder: str | None = None
        self._heading: list[str] | None = None
        self._anchor_url: str | None = None
        self._anchor_title: list[str] | None = None
        self.bookmarks: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.casefold()
        if name == "dl":
            self._dl_depth += 1
            if self._pending_folder:
                self._folder_names.append(self._pending_folder)
                self._folder_depths.append(self._dl_depth)
                self._pending_folder = None
        elif name == "h3":
            self._heading = []
            self._pending_folder = None
        elif name == "a":
            values = {key.casefold(): value or "" for key, value in attrs}
            self._anchor_url = values.get("href", "")
            self._anchor_title = []

    def handle_endtag(self, tag: str) -> None:
        name = tag.casefold()
        if name == "h3" and self._heading is not None:
            self._pending_folder = "".join(self._heading).strip() or None
            self._heading = None
        elif name == "a" and self._anchor_title is not None:
            url = (self._anchor_url or "").strip()
            title = "".join(self._anchor_title).strip()
            parsed = urlsplit(url)
            if parsed.scheme.casefold() in {"http", "https"} and parsed.netloc:
                self.bookmarks.append({
                    "title": title or url,
                    "url": url,
                    "folder_path": "/".join(self._folder_names),
                })
            self._anchor_url = None
            self._anchor_title = None
        elif name == "dl":
            while self._folder_depths and self._folder_depths[-1] == self._dl_depth:
                self._folder_depths.pop()
                self._folder_names.pop()
            self._dl_depth = max(0, self._dl_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._heading is not None:
            self._heading.append(data)
        if self._anchor_title is not None:
            self._anchor_title.append(data)


def parse_bookmarks(html_text: str) -> list[dict[str, str]]:
    """Parse web links from a Netscape-format browser bookmark export."""
    if not isinstance(html_text, str):
        raise ValueError("书签 HTML 必须是文本")
    parser = _BookmarkHTMLParser()
    parser.feed(html_text)
    parser.close()
    return parser.bookmarks


def import_bookmarks(
    store: MemoryStore, bookmarks: list[dict[str, str]]
) -> dict[str, object]:
    """Import parsed bookmarks idempotently by URL and report added/existing counts."""
    added = 0
    existing = 0
    records: dict[int, dict[str, object]] = {}
    for bookmark in bookmarks:
        record, was_added = store.add_bookmark(
            bookmark.get("title", ""),
            bookmark.get("url", ""),
            bookmark.get("folder_path", ""),
        )
        added += int(was_added)
        existing += int(not was_added)
        records[int(record["id"])] = record
    return {"added": added, "existing": existing, "records": list(records.values())}
