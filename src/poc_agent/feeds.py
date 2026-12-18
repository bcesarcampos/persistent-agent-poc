"""Read-only HTTP GET of a fixed list of public feeds.

The model chooses a feed id. It cannot pass a URL, a host, or an HTTP method.
Redirects are rejected. Nothing in this module sends a request body.
"""

from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from langchain_core.tools import tool

# The read stops here so a huge response cannot fill memory. The model sees
# ``prepare_feed_text``, which is capped by ``MAX_RESPONSE_CHARS``.
MAX_RESPONSE_BYTES = 256_000
# Two feeds at this cap are 40_000 characters. The input estimate is one
# token per character, so both bodies fit under the 60_000 history budget
# (three fifths of the 100_000 input cap) with room for the system prompt,
# and stay well under that input cap. Compaction usually stays far below it.
MAX_RESPONSE_CHARS = 20_000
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
_LINK_LINE = re.compile(r"(?m)^link:[ \t]*(https://\S+)")
_ENTRY = re.compile(r"<entry\b[^>]*>(.*?)</entry>", re.IGNORECASE | re.DOTALL)
_HTML_BREAK = re.compile(r"<\s*(?:br|/p|p|div|/div|li|/li)\b[^>]*>", re.IGNORECASE)
_HTML_TAG = re.compile(r"<[^>]+>")
_HN_ITEM = "https://news.ycombinator.com/item?id="
_HN_KEEP = ("title", "url", "objectID", "author", "points", "num_comments", "created_at", "story_text")
# Story URL fields in a Hacker News payload, including a body cut mid-JSON.
# ``_highlightResult`` nests ``url`` as an object, so it does not match.
_HN_LOOSE_EVENT = re.compile(
    r'"objectID"\s*:\s*"(?P<oid>\d+)"'
    r'|"objectID"\s*:\s*(?P<oid_bare>\d+)'
    r'|"url"\s*:\s*"(?P<https>https://[^"\\]+)"'
    r'|"url"\s*:\s*"(?P<other>(?!https://)[^"\\]*)"'
    r'|(?P<null>"url"\s*:\s*null)'
)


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
    text = prepare_feed_text(feed_id, text)
    return f"source_url: {url}\n\n{text}"


def prepare_feed_text(feed_id: str, text: str) -> str:
    """Return the body the model reads and the schedule hashes.

    arXiv Atom becomes one block per closed ``<entry>``: title, dates,
    authors, the abstract ``link:``, and the summary. Hacker News JSON
    becomes ``{"hits": [...]}`` with the story fields only, so a long
    ``_highlightResult`` cannot push later stories past the char cap.
    Item links are kept when a body is shortened to ``MAX_RESPONSE_CHARS``.
    Any other body is returned unchanged, or cut at that cap when longer.
    """
    if feed_id == "arxiv":
        entries = _arxiv_entries(text)
        if entries:
            return _fit_arxiv(entries)
    elif feed_id == "hackernews":
        hits = _hn_compact_hits(text)
        if hits is not None:
            return _fit_hn(hits)
    if len(text) > MAX_RESPONSE_CHARS:
        return text[:MAX_RESPONSE_CHARS] + "\n[truncated]"
    return text


def item_urls_from_tool_text(text: str) -> list[str]:
    """Item links in one ``read_public_feed`` result, not the feed endpoint.

    arXiv contributes each entry's ``rel="alternate"`` https link, and each
    compact ``link:`` line. Hacker News contributes each hit's ``url`` when
    it is https, otherwise the discussion URL for that ``objectID``. A cut-off
    JSON body still contributes the story URLs whose ``url`` field arrived.
    A body that is neither is empty.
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
    for href in _alternate_hrefs(body):
        if href not in found:
            found.append(href)
    for href in _LINK_LINE.findall(body):
        cleaned = href.rstrip(".,;)")
        if cleaned not in found:
            found.append(cleaned)
    return found


def _hackernews_item_urls(body: str) -> list[str]:
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        # A char cap used to cut the JSON mid-object. ``json.loads`` then
        # failed and every story URL was dropped, including ones already
        # visible in the text. Scan the story ``url`` and ``objectID`` fields
        # that did arrive. Nested ``_highlightResult`` urls are not fields.
        return _hackernews_item_urls_loose(body)
    hits = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        return []
    found: list[str] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        _append_hn_hit_url(found, hit.get("url"), hit.get("objectID"))
    return found


def _append_hn_hit_url(found: list[str], url: object, object_id: object) -> None:
    if isinstance(url, str) and url.startswith("https://"):
        if url not in found:
            found.append(url)
        return
    discussion = _discussion_url(object_id)
    if discussion and discussion not in found:
        found.append(discussion)


def _discussion_url(object_id: object) -> str | None:
    if isinstance(object_id, bool):
        return None
    if isinstance(object_id, int):
        object_id = str(object_id)
    if isinstance(object_id, str) and object_id.isdigit():
        return f"{_HN_ITEM}{object_id}"
    return None


def _hackernews_item_urls_loose(body: str) -> list[str]:
    """Story URLs from a truncated Hacker News payload.

    A hit is one ``objectID`` plus the ``url`` field next to it, in either
    order. An https ``url`` is the item link. ``null`` or a non-https ``url``
    uses the discussion URL. An id whose ``url`` was cut off is skipped,
    because that story URL may have been https. An https ``url`` whose id was
    cut off is still kept.
    """
    found: list[str] = []
    pending_oid: str | None = None
    pending_url: tuple[str, str] | None = None

    def flush() -> None:
        nonlocal pending_oid, pending_url
        if pending_url is None:
            pending_oid = None
            return
        kind, value = pending_url
        if kind == "https":
            if value not in found:
                found.append(value)
        elif pending_oid:
            discussion = f"{_HN_ITEM}{pending_oid}"
            if discussion not in found:
                found.append(discussion)
        pending_oid = None
        pending_url = None

    for match in _HN_LOOSE_EVENT.finditer(body):
        oid = match.group("oid") or match.group("oid_bare")
        if oid:
            if pending_url is not None and pending_oid is None:
                pending_oid = oid
                flush()
                continue
            if pending_oid is not None and pending_url is None:
                # The previous id was cut off before its url field.
                pending_oid = oid
                continue
            flush()
            pending_oid = oid
            continue
        kind = "https" if match.group("https") else "missing"
        value = match.group("https") or ""
        if pending_oid is not None and pending_url is None:
            pending_url = (kind, value)
            flush()
            continue
        if pending_url is not None:
            flush()
        pending_url = (kind, value)
    flush()
    return found


def _arxiv_entries(text: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for fragment in _ENTRY.findall(text):
        hrefs = _alternate_hrefs(fragment)
        entry = {
            "title": _xml_text(fragment, "title"),
            "published": _xml_text(fragment, "published"),
            "updated": _xml_text(fragment, "updated"),
            "authors": _xml_names(fragment),
            "link": hrefs[0] if hrefs else "",
            "summary": _xml_text(fragment, "summary"),
        }
        if any(entry.values()):
            entries.append(entry)
    return entries


def _fit_arxiv(entries: list[dict[str, str]]) -> str:
    items = [dict(entry) for entry in entries]
    body = _render_arxiv(items)
    while len(body) > MAX_RESPONSE_CHARS:
        longest = max(range(len(items)), key=lambda index: len(items[index].get("summary") or ""))
        summary = items[longest].get("summary") or ""
        if len(summary) <= 80:
            break
        items[longest]["summary"] = summary[: len(summary) - 400].rstrip() + "..."
        body = _render_arxiv(items)
    if len(body) <= MAX_RESPONSE_CHARS:
        return body
    return body[:MAX_RESPONSE_CHARS] + "\n[truncated]"


def _render_arxiv(entries: list[dict[str, str]]) -> str:
    blocks: list[str] = []
    for entry in entries:
        lines = ["entry:"]
        for key in ("title", "published", "updated", "authors", "link", "summary"):
            value = entry.get(key) or ""
            if value:
                lines.append(f"{key}: {value}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _hn_compact_hits(text: str) -> list[dict[str, Any]] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    hits = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        return None
    compact: list[dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        item: dict[str, Any] = {}
        for key in _HN_KEEP:
            if key not in hit:
                continue
            value = hit[key]
            if key == "objectID" and isinstance(value, int) and not isinstance(value, bool):
                value = str(value)
            if key == "story_text" and isinstance(value, str):
                value = _html_to_text(value)
            item[key] = value
        compact.append(item)
    return compact


def _fit_hn(hits: list[dict[str, Any]]) -> str:
    items = [dict(hit) for hit in hits]
    body = _render_hn(items)
    while len(body) > MAX_RESPONSE_CHARS:
        longest = max(range(len(items)), key=lambda index: len(str(items[index].get("story_text") or "")))
        story = items[longest].get("story_text")
        if not isinstance(story, str) or len(story) <= 80:
            break
        items[longest]["story_text"] = story[: len(story) - 400].rstrip() + "..."
        body = _render_hn(items)
    if len(body) <= MAX_RESPONSE_CHARS:
        return body
    return body[:MAX_RESPONSE_CHARS] + "\n[truncated]"


def _render_hn(hits: list[dict[str, Any]]) -> str:
    return json.dumps({"hits": hits}, ensure_ascii=False, indent=2)


def _alternate_hrefs(fragment: str) -> list[str]:
    found: list[str] = []
    for tag in _LINK_TAG.findall(fragment):
        attrs: dict[str, str] = {}
        for match in _ATTR.finditer(tag):
            value = match.group(2) if match.group(2) is not None else match.group(3) or ""
            attrs[match.group(1)] = value
        if attrs.get("rel") != "alternate":
            continue
        href = html.unescape(attrs.get("href") or "")
        if href.startswith("https://") and href not in found:
            found.append(href)
    return found


def _xml_text(fragment: str, tag: str) -> str:
    match = re.search(rf"<{tag}\b[^>]*>(.*?)</{tag}>", fragment, re.IGNORECASE | re.DOTALL)
    if not match:
        return ""
    return _plain_text(match.group(1))


def _xml_names(fragment: str) -> str:
    names: list[str] = []
    for raw in re.findall(r"<name\b[^>]*>(.*?)</name>", fragment, re.IGNORECASE | re.DOTALL):
        name = _plain_text(raw)
        if name and name not in names:
            names.append(name)
    return ", ".join(names)


def _plain_text(value: str) -> str:
    text = html.unescape(_HTML_TAG.sub("", value))
    return re.sub(r"\s+", " ", text).strip()


def _html_to_text(value: str) -> str:
    text = _HTML_BREAK.sub("\n", value)
    text = html.unescape(_HTML_TAG.sub("", text))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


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
