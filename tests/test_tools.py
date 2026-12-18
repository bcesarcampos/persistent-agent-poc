"""The only external tool is an allowlisted HTTP GET."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Self

import pytest

from poc_agent.agent import history_input_budget, load_instructions
from poc_agent.feeds import (
    MAX_RESPONSE_CHARS,
    PUBLIC_FEEDS,
    FeedFetchError,
    _NoRedirect,
    fetch_feed,
    item_urls_from_tool_text,
)


class _Body:
    def __init__(self, payload: bytes, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            return self._payload
        return self._payload[:size]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


def test_fetch_issues_get_for_an_allowlisted_url_only() -> None:
    seen: list[tuple[str, str]] = []

    def opener(request, timeout):  # type: ignore[no-untyped-def]
        seen.append((request.get_method(), request.full_url))
        assert timeout == 15
        assert request.data is None
        return _Body(b"<feed>persistent agents</feed>")

    text = fetch_feed("arxiv", opener=opener)
    assert seen == [("GET", PUBLIC_FEEDS["arxiv"]["url"])]
    assert text.startswith("source_url: https://export.arxiv.org/")
    assert "persistent agents" in text


def test_unknown_feed_does_not_call_the_opener() -> None:
    def opener(request, timeout):  # type: ignore[no-untyped-def]
        raise AssertionError("opener must not be called")

    with pytest.raises(FeedFetchError, match="unknown feed_id"):
        fetch_feed("https://example.invalid/secret", opener=opener)


def test_redirects_are_refused() -> None:
    with pytest.raises(FeedFetchError, match="redirect blocked"):
        _NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://example.invalid/")


def test_two_capped_feeds_stay_under_the_input_budget() -> None:
    """Two full feed bodies, plus prompt allowance, stay under the history budget.

    The history budget is three fifths of the 100_000 input cap. The allowance
    covers the system prompt and the tool schema. The cap itself is one token
    per character, so this is the whole prepared request before prior turns.
    """
    budget = history_input_budget(100_000)
    prompt_allowance = 8_000
    assert len(load_instructions()) < prompt_allowance
    assert 2 * MAX_RESPONSE_CHARS + prompt_allowance <= budget
    assert 2 * MAX_RESPONSE_CHARS + prompt_allowance < 100_000


def test_compact_arxiv_keeps_the_entry_a_12000_cut_would_split() -> None:
    raw = _fat_arxiv()
    assert raw.decode().find("FIFTH-ABSTRACT-MARKER") > 12_000
    text = fetch_feed("arxiv", opener=_opener(raw))
    body = text.split("\n\n", 1)[1]
    assert "FIFTH-ABSTRACT-MARKER" in body
    assert "2026-12-18T00:00:01Z" not in body
    assert len(body) <= MAX_RESPONSE_CHARS
    assert "[truncated]" not in body
    links = [f"https://arxiv.org/abs/2611.0000{i}v1" for i in range(1, 6)]
    assert item_urls_from_tool_text(text) == links
    fifth = body.split("entry:")[-1]
    assert "Paper 5" in fifth
    assert fifth.index("title:") < fifth.index("link:") < fifth.index("summary:")
    assert "FIFTH-ABSTRACT-MARKER" in fifth


def test_compact_hackernews_keeps_story_urls_past_the_old_12000_cut() -> None:
    raw = _fat_hackernews()
    decoded = raw.decode()
    cubebot = "https://github.com/vicotrbb/cubebot"
    assert decoded.find(cubebot) > 12_000
    truncated = decoded[:12_000]
    with pytest.raises(json.JSONDecodeError):
        json.loads(truncated)
    early = [
        "https://coderats.llc/",
        "https://comemor.tech/",
        "https://agentlayover.io",
    ]
    salvaged = item_urls_from_tool_text(truncated)
    assert salvaged == early
    assert cubebot not in salvaged
    assert "highlight.example" not in " ".join(salvaged)

    text = fetch_feed("hackernews", opener=_opener(raw))
    body = text.split("\n\n", 1)[1]
    assert len(body) <= MAX_RESPONSE_CHARS
    assert "[truncated]" not in body
    parsed = json.loads(body)
    urls = [hit["url"] for hit in parsed["hits"]]
    assert urls == [
        *early,
        cubebot,
        "https://github.com/octelium/cordium",
    ]
    assert item_urls_from_tool_text(text) == urls
    assert "Cubebot" in body
    assert "_highlightResult" not in body


def test_oversized_hackernews_story_keeps_every_hit_url() -> None:
    hits = [
        {
            "title": f"Story {index}",
            "url": f"https://example.test/story-{index}",
            "objectID": str(index),
            "story_text": "word " * 8_000,
        }
        for index in range(1, 6)
    ]
    raw = json.dumps({"hits": hits}).encode()
    assert len(raw) > MAX_RESPONSE_CHARS
    text = fetch_feed("hackernews", opener=_opener(raw))
    body = text.split("\n\n", 1)[1]
    assert len(body) <= MAX_RESPONSE_CHARS
    parsed = json.loads(body)
    assert [hit["url"] for hit in parsed["hits"]] == [f"https://example.test/story-{i}" for i in range(1, 6)]
    assert item_urls_from_tool_text(text) == [hit["url"] for hit in parsed["hits"]]


def test_integer_object_id_without_a_story_url_uses_the_discussion_link() -> None:
    text = json.dumps({"hits": [{"title": "Ask HN", "url": None, "objectID": 42}]})
    assert item_urls_from_tool_text(text) == ["https://news.ycombinator.com/item?id=42"]


def test_feed_module_only_builds_get_requests() -> None:
    source = Path("src/poc_agent/feeds.py").read_text(encoding="utf-8")
    assert 'method="GET"' in source
    for banned in (
        'method="POST"',
        'method="PUT"',
        'method="DELETE"',
        'method="PATCH"',
        ".post(",
        ".put(",
        ".delete(",
        ".patch(",
    ):
        assert banned not in source


def _opener(payload: bytes):
    def opener(request, timeout):  # type: ignore[no-untyped-def]
        assert request.get_method() == "GET"
        assert timeout == 15
        return _Body(payload)

    return opener


def _fat_arxiv() -> bytes:
    parts = ['<?xml version="1.0"?><feed><updated>2026-12-18T00:00:01Z</updated>']
    for index in range(1, 6):
        summary = "A" * 2_800
        if index == 5:
            summary += "FIFTH-ABSTRACT-MARKER"
        parts.append(
            "<entry>"
            f"<title>Paper {index}</title>"
            f"<updated>2026-12-0{index}T00:00:00Z</updated>"
            f"<author><name>Author {index}</name></author>"
            f"<summary>{summary}</summary>"
            f'<link href="https://arxiv.org/abs/2611.0000{index}v1" rel="alternate" type="text/html"/>'
            "</entry>"
        )
    parts.append("</feed>")
    return "".join(parts).encode()


def _fat_hackernews() -> bytes:
    stories = [
        ("Sudoer", "https://coderats.llc/", "1"),
        ("CoMemor", "https://comemor.tech/", "2"),
        ("Layover", "https://agentlayover.io", "3"),
        ("Show HN: Cubebot", "https://github.com/vicotrbb/cubebot", "4"),
        ("Cordium", "https://github.com/octelium/cordium", "5"),
    ]
    hits = []
    for title, url, object_id in stories:
        hits.append(
            {
                "_highlightResult": {"url": {"value": f"https://highlight.example/{object_id}"}},
                "objectID": object_id,
                "story_text": "s" * 3_500,
                "title": title,
                "url": url,
            }
        )
    return json.dumps({"hits": hits, "processingTimeMS": 4}).encode()
