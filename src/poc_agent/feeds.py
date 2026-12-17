"""Read-only HTTP GET of a fixed list of public feeds.

The model chooses a feed id. It cannot pass a URL, a host, or an HTTP method.
Redirects are rejected. Nothing in this module sends a request body.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from langchain_core.tools import tool

MAX_RESPONSE_BYTES = 48_000
MAX_RESPONSE_CHARS = 12_000
_USER_AGENT = "poc-agent/0.1 (read-only research watcher)"

_ARXIV_QUERY = urlencode(
    {
        "search_query": 'all:"persistent agents"',
        "start": "0",
        "max_results": "5",
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
)
_HN_QUERY = urlencode(
    {
        "query": "persistent AI agents",
        "tags": "story",
        "hitsPerPage": "5",
    }
)

PUBLIC_FEEDS: dict[str, dict[str, str]] = {
    "arxiv": {
        "description": "Recent arXiv submissions matching persistent agents",
        "url": f"https://export.arxiv.org/api/query?{_ARXIV_QUERY}",
    },
    "hackernews": {
        "description": "Recent Hacker News stories matching persistent AI agents",
        "url": f"https://hn.algolia.com/api/v1/search_by_date?{_HN_QUERY}",
    },
}

Opener = Callable[..., Any]

_LINK_TAG = re.compile(r"<link\b[^>]*/?>", re.IGNORECASE)
_ATTR = re.compile(r"""([:\w]+)[ \t]*=[ \t]*(?:"([^"]*)"|'([^']*)')""")
_SOURCE_URL = re.compile(r"^source_url:[ \t]*(\S+)", re.MULTILINE)
_HN_ITEM = "https://news.ycombinator.com/item?id="


class FeedFetchError(ValueError):
    """A feed id was rejected or the GET failed before a body was accepted."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so a feed response cannot send the client to another host."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        raise FeedFetchError(f"redirect blocked ({code})")


def _default_open(request: urllib.request.Request, timeout: float) -> Any:
    opener = urllib.request.build_opener(_NoRedirect)
    return opener.open(request, timeout=timeout)


def fetch_feed(feed_id: str, *, opener: Opener | None = None, timeout: float = 15) -> str:
    """GET one configured feed and return its text, prefixed with the source URL.

    Raises:
        FeedFetchError: ``feed_id`` is not in ``PUBLIC_FEEDS``, the URL is not
            https, the server redirects, or the response status is not 200.
    """
    spec = PUBLIC_FEEDS.get(feed_id)
    if spec is None:
        known = ", ".join(sorted(PUBLIC_FEEDS))
        raise FeedFetchError(f"unknown feed_id {feed_id!r}; expected one of: {known}")
    url = spec["url"]
    if not url.startswith("https://"):
        raise FeedFetchError(f"feed {feed_id} is not an https URL")
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": _USER_AGENT, "Accept": "application/xml, application/json, text/plain"},
    )
    open_request = opener or _default_open
    try:
        with open_request(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = getattr(response, "code", 200)
            if status != 200:
                raise FeedFetchError(f"HTTP {status} for feed {feed_id}")
            payload = response.read(MAX_RESPONSE_BYTES + 1)
    except FeedFetchError:
        raise
    except urllib.error.HTTPError as exc:
        raise FeedFetchError(f"HTTP {exc.code} for feed {feed_id}") from exc
    except urllib.error.URLError as exc:
        raise FeedFetchError(f"GET failed for feed {feed_id}") from exc
    if not isinstance(payload, bytes):
        raise FeedFetchError(f"feed {feed_id} did not return bytes")
    text = payload[:MAX_RESPONSE_BYTES].decode("utf-8", errors="replace")
    if len(text) > MAX_RESPONSE_CHARS:
        text = text[:MAX_RESPONSE_CHARS] + "\n[truncated]"
    return f"source_url: {url}\n\n{text}"


def item_urls_from_tool_text(text: str) -> list[str]:
    """Item links in one ``read_public_feed`` result, not the feed endpoint.

    arXiv contributes each entry's ``rel="alternate"`` https link. Hacker
    News contributes each hit's ``url`` when it is https, otherwise the
    discussion URL for that ``objectID``. A body that is neither is empty.
    """
    source = _SOURCE_URL.findall(text)
    body = text.split("\n\n", 1)[1] if "\n\n" in text else text
    feed_url = source[0] if source else ""
    if "arxiv.org" in feed_url:
        return _arxiv_item_urls(body)
    if "hn.algolia.com" in feed_url or "news.ycombinator.com" in feed_url:
        return _hackernews_item_urls(body)
    if "<feed" in body or "<entry" in body:
        return _arxiv_item_urls(body)
    return _hackernews_item_urls(body)


def _arxiv_item_urls(body: str) -> list[str]:
    found: list[str] = []
    for tag in _LINK_TAG.findall(body):
        attrs: dict[str, str] = {}
        for match in _ATTR.finditer(tag):
            value = match.group(2) if match.group(2) is not None else match.group(3) or ""
            attrs[match.group(1)] = value
        if attrs.get("rel") != "alternate":
            continue
        href = attrs.get("href") or ""
        if href.startswith("https://") and href not in found:
            found.append(href)
    return found


def _hackernews_item_urls(body: str) -> list[str]:
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return []
    hits = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        return []
    found: list[str] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        url = hit.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            if url not in found:
                found.append(url)
            continue
        object_id = hit.get("objectID")
        if isinstance(object_id, str) and object_id.isdigit():
            discussion = f"{_HN_ITEM}{object_id}"
            if discussion not in found:
                found.append(discussion)
    return found


def build_feed_tool(opener: Opener | None = None) -> Any:
    """Build the only tool the research agent is offered.

    ``opener`` replaces the network call in tests. Production uses a GET opener
    that rejects redirects.
    """
    feed_list = "; ".join(
        f"{feed_id} ({spec['description']})" for feed_id, spec in sorted(PUBLIC_FEEDS.items())
    )

    def read_public_feed(feed_id: str) -> str:
        """Read-only HTTP GET of one configured public feed.

        ``feed_id`` must be one of the configured ids. The tool does not accept
        a URL or an HTTP method.
        """
        try:
            return fetch_feed(feed_id, opener=opener)
        except FeedFetchError as exc:
            return f"Error: {exc}"

    read_public_feed.__doc__ = (
        "Read-only HTTP GET of one configured public feed. "
        f"feed_id must be one of: {feed_list}. "
        "No other URL, host, or HTTP method is requested. "
        "The response starts with source_url."
    )
    return tool(read_public_feed)
