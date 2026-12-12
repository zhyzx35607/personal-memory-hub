"""Helpers for identifying the same browser bookmark URL."""

from urllib.parse import urlsplit, urlunsplit


def bookmark_url_key(url: str) -> str:
    """Normalize an HTTP(S) bookmark URL using the importer's deduplication rules."""
    normalized_url = url.strip()
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in normalized_url):
        raise ValueError("bookmark URL must use http or https")
    parsed = urlsplit(normalized_url)
    scheme = parsed.scheme.casefold()
    if (
        scheme not in {"http", "https"}
        or not parsed.hostname
        or any(
            char.isspace() or char == "\\" or ord(char) < 0x20 or ord(char) == 0x7F
            for char in parsed.netloc
        )
    ):
        raise ValueError("bookmark URL must use http or https")
    host = parsed.hostname.casefold()
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("bookmark URL has an invalid port") from error
    if ":" in host:
        host = f"[{host}]"
    if port is not None and not (
        scheme == "http" and port == 80 or scheme == "https" and port == 443
    ):
        host = f"{host}:{port}"
    if parsed.username:
        credentials = parsed.username
        if parsed.password:
            credentials += f":{parsed.password}"
        host = f"{credentials}@{host}"
    return urlunsplit((scheme, host, parsed.path or "/", parsed.query, ""))
