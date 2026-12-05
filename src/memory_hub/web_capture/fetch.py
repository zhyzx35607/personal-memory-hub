"""Fetch and extract readable text from an explicitly submitted web page."""

from __future__ import annotations

import ipaddress
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

_MAX_PAGE_BYTES = 5_000_000
_TIMEOUT_SECONDS = 20
_SKIP_TAGS = {
    "aside",
    "button",
    "canvas",
    "footer",
    "form",
    "head",
    "iframe",
    "nav",
    "noscript",
    "script",
    "select",
    "style",
    "svg",
    "template",
    "textarea",
    "video",
}
_BLOCK_TAGS = {
    "article",
    "blockquote",
    "br",
    "dd",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "li",
    "main",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tr",
    "ul",
}
_CONTENT_HINTS = re.compile(
    r"(?:^|[-_ ])(?:article|body|content|entry|maintext|post|story|text)(?:$|[-_ ])", re.I
)
_NOISE_HINTS = re.compile(
    r"(?:^|[-_ ])(?:ad|ads|banner|comment|cookie|footer|header|menu|nav|popup|related|share|sidebar|social)(?:$|[-_ ])",
    re.I,
)


def _validate_url(url: str, *, allow_local: bool) -> None:
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Enter a complete HTTP(S) URL.")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("URLs containing a username or password are not supported.")
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError("The URL contains an invalid port.")
        if allow_local:
            return
        host = parsed.hostname.rstrip(".")
        try:
            addresses = {ipaddress.ip_address(host)}
        except ValueError:
            try:
                addresses = {
                    ipaddress.ip_address(result[4][0])
                    for result in socket.getaddrinfo(
                        host, port or (443 if parsed.scheme == "https" else 80)
                    )
                }
            except OSError as error:
                raise ValueError(f"The page host could not be resolved: {host}") from error
        if not addresses or any(not address.is_global for address in addresses):
            raise ValueError("Only public web pages can be captured.")
    except ValueError:
        raise
    except (TypeError, UnicodeError) as error:
        raise ValueError("Enter a complete HTTP(S) URL.") from error


class _PublicRedirects(HTTPRedirectHandler):
    def __init__(self, allow_local: bool):
        super().__init__()
        self.allow_local = allow_local

    def redirect_request(self, request, file, code, message, headers, new_url):
        target = urljoin(request.full_url, new_url)
        _validate_url(target, allow_local=self.allow_local)
        return super().redirect_request(request, file, code, message, headers, target)


class _ReadableHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_stack: list[str] = []
        self._target_stack: list[tuple[str, list[str]]] = []
        self._completed_targets: list[list[str]] = []
        self._all: list[str] = []
        self._title_parts: list[str] = []
        self._h1_parts: list[str] = []
        self._in_title = False
        self._in_h1 = False
        self._meta_title = ""

    @staticmethod
    def _has_noise(attrs: dict[str, str | None]) -> bool:
        role = (attrs.get("role") or "").casefold()
        labels = " ".join((attrs.get("id") or "", attrs.get("class") or "", role))
        return bool(_NOISE_HINTS.search(labels)) or role in {"navigation", "contentinfo", "banner"}

    @staticmethod
    def _is_content_target(tag: str, attrs: dict[str, str | None]) -> bool:
        if tag in {"article", "main"}:
            return True
        labels = " ".join((attrs.get("id") or "", attrs.get("class") or ""))
        return bool(_CONTENT_HINTS.search(labels))

    def handle_starttag(self, tag: str, raw_attrs: list[tuple[str, str | None]]) -> None:
        attrs = dict(raw_attrs)
        if tag == "title":
            self._in_title = True
        if tag == "h1":
            self._in_h1 = True
            self._h1_parts.append("")
        if tag == "meta" and (attrs.get("property") or "").casefold() in {
            "og:title",
            "twitter:title",
        }:
            self._meta_title = attrs.get("content") or self._meta_title
        if self._skip_stack:
            if tag not in {
                "area",
                "base",
                "br",
                "col",
                "embed",
                "hr",
                "img",
                "input",
                "link",
                "meta",
                "param",
                "source",
                "track",
                "wbr",
            }:
                self._skip_stack.append(tag)
            return
        if tag in _SKIP_TAGS or self._has_noise(attrs):
            if tag not in {
                "area",
                "base",
                "br",
                "col",
                "embed",
                "hr",
                "img",
                "input",
                "link",
                "meta",
                "param",
                "source",
                "track",
                "wbr",
            }:
                self._skip_stack.append(tag)
            return
        if self._is_content_target(tag, attrs):
            self._target_stack.append((tag, []))
        if tag in _BLOCK_TAGS:
            self._all.append("\n")
            for _, parts in self._target_stack:
                parts.append("\n")
        elif tag in {"a", "em", "i", "span", "strong", "b"}:
            self._all.append(" ")
            for _, parts in self._target_stack:
                parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag == "h1":
            self._in_h1 = False
        if self._skip_stack:
            if tag in self._skip_stack:
                del self._skip_stack[
                    len(self._skip_stack) - 1 - self._skip_stack[::-1].index(tag) :
                ]
            return
        if tag in _BLOCK_TAGS:
            self._all.append("\n")
            for _, parts in self._target_stack:
                parts.append("\n")
        elif tag in {"a", "em", "i", "span", "strong", "b"}:
            self._all.append(" ")
            for _, parts in self._target_stack:
                parts.append(" ")
        for index in range(len(self._target_stack) - 1, -1, -1):
            if self._target_stack[index][0] == tag:
                self._completed_targets.extend(parts for _, parts in self._target_stack[index:])
                del self._target_stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_h1:
            self._h1_parts.append(data)
        if self._skip_stack or self._in_title:
            return
        self._all.append(data)
        for _, parts in self._target_stack:
            parts.append(data)

    @staticmethod
    def _clean(parts: list[str]) -> str:
        lines = [re.sub(r"\s+", " ", line).strip() for line in "".join(parts).splitlines()]
        return "\n".join(line for line in lines if line)

    def result(self) -> tuple[str, str]:
        candidates = [self._clean(parts) for parts in self._completed_targets]
        candidates.extend(self._clean(parts) for _, parts in self._target_stack)
        selected = max(candidates, key=len, default="")
        text = selected or self._clean(self._all)
        title = (
            self._clean(self._title_parts)
            or self._meta_title.strip()
            or self._clean(self._h1_parts)
        )
        return title, text


def capture_url(url: str, *, allow_local: bool = False) -> dict[str, str]:
    """Fetch an explicitly submitted article URL and return its readable snapshot.

    Local/private hosts are rejected unless ``allow_local`` is explicitly enabled for a
    development fixture. This function never sends credentials or browser cookies.
    """
    source_url = url.strip() if isinstance(url, str) else ""
    _validate_url(source_url, allow_local=allow_local)
    request = Request(
        source_url,
        headers={
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
            "User-Agent": "MemoryHub/1.0",
        },
    )
    opener = build_opener(_PublicRedirects(allow_local))
    try:
        with opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
            content_type = response.headers.get_content_type().casefold()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise ValueError("The URL did not return an HTML page.")
            payload = response.read(_MAX_PAGE_BYTES + 1)
            charset = response.headers.get_content_charset() or "utf-8"
    except ValueError:
        raise
    except HTTPError as error:
        raise ValueError(f"The page returned HTTP {error.code}.") from error
    except (URLError, OSError, TimeoutError) as error:
        reason = getattr(error, "reason", error)
        raise ValueError(f"Could not fetch the page: {reason}") from error
    if len(payload) > _MAX_PAGE_BYTES:
        raise ValueError("The page is larger than the 5 MB capture limit.")

    try:
        html = payload.decode(charset, errors="replace")
    except LookupError:
        html = payload.decode("utf-8", errors="replace")
    parser = _ReadableHTML()
    parser.feed(html)
    title, text = parser.result()
    if len(text) < 40 or len(text.split()) < 5:
        raise ValueError("No readable article text was found on that page.")
    return {
        "title": title or "Untitled page",
        "text": text,
        "source_url": source_url,
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
