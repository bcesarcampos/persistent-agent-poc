"""Deterministic graders for the offline eval fixtures.

String and URL checks only. This module does not call a model and does not
open a network connection.

``omit_urls`` and ``must_not_mention`` are optional. When they are absent,
G1 and G5 keep their previous meaning. G2 also fails when the summary
contains an empty markdown link (``[title]()`` or ``[]()``).
"""

from __future__ import annotations

import re
from typing import Any

_SOURCE_URL = re.compile(r"^source_url:[ \t]*(\S+)", re.MULTILINE)
_HTTPS_URL = re.compile(r"https://[^\s<>\"'`]+")
_EMPTY_MD_LINK = re.compile(r"\[[^\]]*\]\(\s*\)")
_TRAILING = ".,;:!?>"


def grade(case: dict[str, Any], summary: str) -> dict[str, bool]:
    """Score ``summary`` against one fixture.

    Keys are ``G1`` through ``G5``. ``True`` means the check passed.

    Optional ``omit_urls`` are source URLs that must stay out of the summary
    (already reported). They are not required by G1, and G2 fails if one
    appears. Optional ``must_not_mention`` snippets fail G5 when they appear.
    """
    text = summary or ""
    errors = _feed_errors(case)
    error_ids = {feed_id for feed_id, _snippets in errors}
    successful = _successful_source_urls(case, error_ids)
    omitted = _string_list(case.get("omit_urls"))
    omitted_set = set(omitted)
    if successful is None:
        required: list[str] | None = None
        allowed: list[str] = []
    else:
        required = [url for url in successful if url not in omitted_set]
        allowed = required
    cited = _https_urls(text)
    mentions = _string_list(case.get("must_mention"))
    banned = _string_list(case.get("must_not_mention"))

    g1 = required is not None and all(url in text for url in required)
    allowed_set = set(allowed)
    g2 = all(url in allowed_set for url in cited)
    g2 = g2 and all(url not in text for url in omitted)
    g2 = g2 and _EMPTY_MD_LINK.search(text) is None
    if errors:
        forbidden = [snippet for _feed_id, snippets in errors for snippet in snippets]
        g3 = "Error" in text and all(feed_id in text for feed_id, _snippets in errors)
        g3 = g3 and all(snippet not in text for snippet in forbidden)
    else:
        g3 = True
    g4 = bool(text.strip())
    g5 = all(snippet in text for snippet in mentions)
    g5 = g5 and all(snippet not in text for snippet in banned)
    return {"G1": g1, "G2": g2, "G3": g3, "G4": g4, "G5": g5}


def _feed_errors(case: dict[str, Any]) -> list[tuple[str, list[str]]]:
    raw = case.get("feed_errors") or []
    if not isinstance(raw, list):
        return []
    parsed: list[tuple[str, list[str]]] = []
    for item in raw:
        if isinstance(item, str):
            parsed.append((item, []))
            continue
        if not isinstance(item, dict):
            continue
        feed_id = item.get("id", item.get("feed"))
        if not isinstance(feed_id, str) or not feed_id:
            continue
        parsed.append((feed_id, _string_list(item.get("must_mention"))))
    return parsed


def _successful_source_urls(case: dict[str, Any], error_ids: set[str]) -> list[str] | None:
    """Source URLs of feeds that did not fail.

    Returns ``None`` when a successful feed has no ``source_url`` line, which
    fails G1. An empty list means every feed failed.
    """
    feeds = case.get("feeds") or {}
    if not isinstance(feeds, dict):
        return []
    urls: list[str] = []
    for feed_id, body in feeds.items():
        if feed_id in error_ids:
            continue
        found = _SOURCE_URL.findall(body if isinstance(body, str) else "")
        if not found:
            return None
        urls.extend(found)
    return urls


def _https_urls(text: str) -> list[str]:
    found: list[str] = []
    for match in _HTTPS_URL.findall(text):
        cleaned = match.rstrip(_TRAILING)
        while cleaned.endswith(")") and cleaned.count("(") < cleaned.count(")"):
            cleaned = cleaned[:-1]
        if cleaned:
            found.append(cleaned)
    return found


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]
