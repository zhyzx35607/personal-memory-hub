"""Parse and import browser bookmarks in Netscape HTML format."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, TypeAlias

from memory_hub.bookmark_urls import bookmark_url_key

if TYPE_CHECKING:
    from memory_hub.store import MemoryStore


Bookmark = dict[str, str | list[str]]
BookmarkSource: TypeAlias = str | Path | Iterable[Bookmark]


class _BookmarkParser(HTMLParser):
    """Read the nested ``DL``/``H3`` structure used by browser exports."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bookmarks: list[Bookmark] = []
        self.folders: list[str] = []
        self._folder_pushes: list[bool] = []
        self._pending_folder: str | None = None
        self._folder_text: list[str] | None = None
        self._bookmark_attrs: dict[str, str] | None = None
        self._bookmark_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        if tag == "h3":
            self._folder_text = []
        elif tag == "a":
            self._bookmark_attrs = {
                key.casefold(): value or "" for key, value in attrs
            }
            self._bookmark_text = []
        elif tag == "dl":
            pending_folder = self._pending_folder
            pushed_folder = pending_folder is not None
            if pending_folder is not None:
                self.folders.append(pending_folder)
                self._pending_folder = None
            self._folder_pushes.append(pushed_folder)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag == "h3" and self._folder_text is not None:
            folder = "".join(self._folder_text).strip()
            self._pending_folder = folder or None
            self._folder_text = None
        elif tag == "a" and self._bookmark_attrs is not None:
            url = self._bookmark_attrs.get("href", "").strip()
            title = "".join(self._bookmark_text).strip() or url
            if url:
                self.bookmarks.append({
                    "title": title,
                    "url": url,
                    "folders": list(self.folders),
                })
            self._bookmark_attrs = None
            self._bookmark_text = []
        elif tag == "dl" and self._folder_pushes:
            if self._folder_pushes.pop():
                self.folders.pop()

    def handle_data(self, data: str) -> None:
        if self._folder_text is not None:
            self._folder_text.append(data)
        if self._bookmark_attrs is not None:
            self._bookmark_text.append(data)


def _parse_html(html: str) -> list[Bookmark]:
    parser = _BookmarkParser()
    parser.feed(html)
    parser.close()
    return parser.bookmarks


def parse_bookmarks(source: str | Path) -> list[Bookmark]:
    """Parse Netscape HTML text or read and parse a bookmark export path.

    Each record contains ``title``, ``url`` and the ordered ``folders`` path.
    Folder bookmarks without a URL are represented in each descendant's path.
    """
    if isinstance(source, Path):
        return _parse_html(source.read_text(encoding="utf-8-sig"))
    if not isinstance(source, str):
        raise TypeError("书签 HTML 必须是文本或文件路径")
    if source.lstrip("\ufeff \t\r\n").startswith("<"):
        return _parse_html(source)
    if not source.strip():
        return []
    path = Path(source).expanduser()
    if path.is_file():
        return _parse_html(path.read_text(encoding="utf-8-sig"))
    if "<" in source:
        return _parse_html(source)
    raise FileNotFoundError(path)


def parse_bookmark_html(html: str) -> list[Bookmark]:
    """Named alias for parsing a Netscape bookmark HTML document."""
    if not isinstance(html, str):
        raise TypeError("书签 HTML 必须是文本")
    return _parse_html(html)


def load_bookmarks(path: str | Path) -> list[Bookmark]:
    """Read a UTF-8 browser bookmark export, including a UTF-8 BOM if present."""
    return parse_bookmarks(path)


def folder_path(bookmark: Bookmark) -> str:
    """Return the display and filter value for a bookmark's folder path."""
    folders = bookmark.get("folders", [])
    return "/".join(str(folder) for folder in folders if str(folder))


def _records(source: BookmarkSource) -> list[Bookmark]:
    if isinstance(source, (Path, str)):
        return parse_bookmarks(source)
    return list(source)


def preview_bookmarks(source: BookmarkSource) -> dict[str, object]:
    """Build a compact import preview with entries and the folder hierarchy."""
    items: list[dict[str, object]] = []
    for item in _records(source):
        raw_folders = item.get("folders")
        if not raw_folders:
            raw_folders = item.get("folder_path", "")
        if isinstance(raw_folders, (list, tuple)):
            folders = [str(folder).strip() for folder in raw_folders if str(folder).strip()]
        else:
            folders = [
                part.strip()
                for part in str(raw_folders or "").split("/")
                if part.strip()
            ]
        title = str(item.get("title") or "")
        url = str(item.get("url") or "").strip()
        try:
            bookmark_url_key(url)
            valid = True
        except ValueError:
            valid = False
        items.append(
            {
                "title": title,
                "url": url,
                "folders": folders,
                "folder_path": "/".join(folders),
                "valid": valid,
            }
        )
    url_counts: dict[str, int] = {}
    invalid_url_count = 0
    for item in items:
        url = str(item["url"]).strip()
        if not item["valid"]:
            invalid_url_count += 1
            continue
        key = bookmark_url_key(url)
        url_counts[key] = url_counts.get(key, 0) + 1
    tree: list[dict[str, object]] = []
    for item in items:
        siblings = tree
        for folder in item["folders"]:
            node = next((entry for entry in siblings if entry["name"] == folder), None)
            if node is None:
                node = {"name": folder, "bookmark_count": 0, "children": []}
                siblings.append(node)
            node["bookmark_count"] = int(node["bookmark_count"]) + 1
            siblings = node["children"]  # type: ignore[assignment]
    repeated_urls = [count for count in url_counts.values() if count > 1]
    return {
        "count": len(items),
        "valid_count": len(items) - invalid_url_count,
        "invalid_url_count": invalid_url_count,
        "unique_url_count": len(url_counts),
        "duplicate_url_group_count": len(repeated_urls),
        "duplicate_bookmark_count": sum(count - 1 for count in repeated_urls),
        "folders": tree,
        "items": items,
    }


def import_bookmarks(
    store: MemoryStore,
    source: BookmarkSource,
    tags: Iterable[str] | str | None = None,
) -> dict[str, object]:
    """Import valid URLs and report how many preview entries were skipped."""
    records = preview_bookmarks(source)["items"]
    valid_records = [item for item in records if item["valid"]]
    result = store.import_bookmarks(valid_records, tags=tags)  # type: ignore[attr-defined]
    result["skipped"] = len(records) - len(valid_records)
    return result


__all__ = [
    "Bookmark",
    "BookmarkSource",
    "folder_path",
    "import_bookmarks",
    "load_bookmarks",
    "parse_bookmark_html",
    "parse_bookmarks",
    "preview_bookmarks",
]
