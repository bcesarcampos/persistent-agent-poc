"""The only external tool is an allowlisted HTTP GET."""

from __future__ import annotations

from pathlib import Path
from typing import Self

import pytest

from poc_agent.feeds import PUBLIC_FEEDS, FeedFetchError, _NoRedirect, fetch_feed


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
