"""Bounded thread history for a long shared thread. No network and no live model."""

from __future__ import annotations

import json
from typing import Self

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from poc_agent.agent import bound_model_messages, history_input_budget, run_thread
from poc_agent.feeds import PUBLIC_FEEDS, item_urls_from_tool_text
from poc_agent.guard import approximate_request_tokens, prepared_request_tokens
from tests.fakes import ScriptedChatModel, make_settings, usage


def test_history_budget_is_three_fifths_of_the_input_cap() -> None:
    assert history_input_budget(100_000) == 60_000
    assert history_input_budget(100_000) < 100_000


def test_twenty_two_ticks_stay_under_the_input_cap_and_keep_recent_memory() -> None:
    """22 sequential turns with two capped feeds and large signatures.

    Older feed bodies and thinking signatures are not sent. The newest prior
    summary is. The current turn, including its signature, is kept for the
    tool loop, but that signature does not count toward the cap.
    """
    feed_chars = 12_000
    signature = "sig-" + ("s" * 20_000)
    messages: list[object] = []
    for tick in range(1, 23):
        messages.append(HumanMessage(content=f"job {tick}"))
        messages.append(
            AIMessage(
                content=[
                    {"type": "thinking", "thinking": f"think {tick}", "signature": f"{signature}-{tick}"},
                    {"type": "text", "text": ""},
                ],
                tool_calls=[
                    {
                        "name": "read_public_feed",
                        "args": {"feed_id": "arxiv"},
                        "id": f"a{tick}",
                        "type": "tool_call",
                    }
                ],
            )
        )
        messages.append(
            ToolMessage(content=f"FEED-BODY-{tick}-" + ("x" * feed_chars), tool_call_id=f"a{tick}")
        )
        messages.append(
            ToolMessage(content=f"HN-BODY-{tick}-" + ("y" * feed_chars), tool_call_id=f"h{tick}")
        )
        messages.append(AIMessage(content=f"SUMMARY-{tick}-" + ("z" * 4_000)))

    budget = history_input_budget(100_000)
    bounded = bound_model_messages(messages, overhead_tokens=1_000, budget=budget)
    blob = _blob(bounded)
    assert "FEED-BODY-1-" not in blob
    assert "HN-BODY-1-" not in blob
    assert "SUMMARY-1-" not in blob
    assert f"{signature}-1" not in blob
    assert "SUMMARY-21-" in blob
    assert "SUMMARY-22-" in blob
    assert "FEED-BODY-22-" in blob
    assert f"{signature}-22" in blob
    estimate = prepared_request_tokens(1_000, bounded)
    assert estimate <= budget
    assert estimate < 100_000
    # The signature is still on the current-turn message, and it is not counted.
    without_signatures = approximate_request_tokens(_request(bounded))
    grown = _grow_signatures(bounded)
    assert approximate_request_tokens(_request(grown)) == without_signatures


def test_current_turn_is_kept_when_prior_summaries_do_not_fit() -> None:
    human = HumanMessage(content="current job")
    tool = ToolMessage(content="CURRENT-FEED", tool_call_id="t")
    messages = [
        HumanMessage(content="old job"),
        AIMessage(content="OLD-SUMMARY-" + ("z" * 5_000)),
        human,
        tool,
    ]
    bounded = bound_model_messages(messages, overhead_tokens=0, budget=100)
    assert bounded[0] is human
    assert bounded[1] is tool
    assert "OLD-SUMMARY-" not in _blob(bounded)


def test_a_single_turn_is_not_rewritten() -> None:
    human = HumanMessage(content="only job")
    tool = ToolMessage(content="feed", tool_call_id="t")
    messages = [human, tool]
    bounded = bound_model_messages(messages, overhead_tokens=10, budget=60_000)
    assert bounded[0] is human
    assert bounded[1] is tool


def test_later_tick_does_not_resend_the_previous_feed_body(tmp_path) -> None:
    settings = make_settings(tmp_path, anthropic_api_key="present")
    opener = _Opener()
    first = ScriptedChatModel(
        responses=[
            _tool("arxiv", "c1"),
            _tool("hackernews", "c2"),
            AIMessage(content="first-summary-marker", usage_metadata=usage()),
        ]
    )
    run_thread(settings=settings, thread_id="research-watcher-2026-12-16", model=first, opener=opener)
    opener.arxiv = b"second-feed"
    second = ScriptedChatModel(
        responses=[AIMessage(content="second-summary-marker", usage_metadata=usage())]
    )
    run_thread(settings=settings, thread_id="research-watcher-2026-12-16", model=second, opener=opener)
    blob = _blob(second.calls[0])
    assert "FEED-BODY-MARKER" not in blob
    assert "first-summary-marker" in blob
    assert approximate_request_tokens(_request(second.calls[0])) < 100_000
    records = json.loads((tmp_path / "memory" / "reported.json").read_text(encoding="utf-8"))
    assert records[0]["summary"]
    assert "first-summary-marker" in records[0]["summary"]


def test_item_links_survive_and_a_repeated_feed_line_does_not_dangle(tmp_path) -> None:
    item_a = "https://arxiv.org/abs/1111.11111v1"
    item_b = "https://arxiv.org/abs/2222.22222v1"
    story = "https://example.test/persistent-agents"
    settings = make_settings(tmp_path, anthropic_api_key="present")
    opener = _Opener()
    opener.arxiv = _atom(item_a)
    opener.hn = _hn(story)
    first = ScriptedChatModel(
        responses=[
            _tool("arxiv", "c1"),
            _tool("hackernews", "c2"),
            AIMessage(content="Agents moved.", usage_metadata=usage()),
        ]
    )
    first_result = run_thread(
        settings=settings,
        thread_id="batch",
        model=first,
        opener=opener,
    )
    assert item_a in first_result.answer
    assert story in first_result.answer
    assert "FEED-BODY-MARKER" not in first_result.answer

    opener.arxiv = _atom(item_b)
    arxiv_url = PUBLIC_FEEDS["arxiv"]["url"]
    hn_url = PUBLIC_FEEDS["hackernews"]["url"]
    second = ScriptedChatModel(
        responses=[
            _tool("arxiv", "d1"),
            _tool("hackernews", "d2"),
            AIMessage(
                content=(
                    f"arXiv feed: {arxiv_url}\n"
                    f"- **HN feed:** {hn_url}\n"
                    f"Old paper {item_a}\n"
                    "Still moving."
                ),
                usage_metadata=usage(),
            ),
        ]
    )
    second_result = run_thread(settings=settings, thread_id="batch", model=second, opener=opener)
    answer = second_result.answer
    assert arxiv_url not in answer
    assert hn_url not in answer
    assert item_a not in answer
    assert item_b in answer
    assert story not in answer
    assert "Still moving." in answer
    assert not any(line.strip().lower().endswith(("feed:", "feed:**")) for line in answer.splitlines())
    records = json.loads((tmp_path / "memory" / "reported.json").read_text(encoding="utf-8"))
    assert item_a in records[0]["source_urls"]
    assert item_b in records[1]["source_urls"]


def test_item_urls_come_only_from_the_current_tick() -> None:
    from poc_agent.agent import _item_urls, _source_urls

    old = (
        "source_url: https://export.arxiv.org/api/query?q=old\n\n"
        '<link href="https://arxiv.org/abs/oldv1" rel="alternate"/>'
    )
    new = (
        "source_url: https://export.arxiv.org/api/query?q=new\n\n"
        '<link href="https://arxiv.org/abs/newv1" rel="alternate"/>'
    )
    result = {
        "messages": [
            HumanMessage(content="tick 1"),
            ToolMessage(content=old, tool_call_id="old"),
            HumanMessage(content="tick 2"),
            ToolMessage(content=new, tool_call_id="new"),
        ]
    }
    assert _item_urls(result) == ["https://arxiv.org/abs/newv1"]
    assert _source_urls(result) == [
        "https://export.arxiv.org/api/query?q=new",
        "https://arxiv.org/abs/newv1",
    ]


def test_legacy_summary_link_is_not_appended_from_an_earlier_tool_message(tmp_path) -> None:
    """A checkpoint can still hold item links that file memory never stored."""
    item_a = "https://arxiv.org/abs/1111.11111v1"
    item_b = "https://arxiv.org/abs/2222.22222v1"
    settings = make_settings(tmp_path, anthropic_api_key="present")
    opener = _Opener()
    opener.arxiv = _atom(item_a)
    opener.hn = _hn("https://example.test/persistent-agents")
    first = ScriptedChatModel(
        responses=[
            _tool("arxiv", "c1"),
            _tool("hackernews", "c2"),
            AIMessage(content="Agents moved.", usage_metadata=usage()),
        ]
    )
    run_thread(settings=settings, thread_id="batch", model=first, opener=opener)
    memory = tmp_path / "memory" / "reported.json"
    records = json.loads(memory.read_text(encoding="utf-8"))
    feed_urls = [
        url
        for url in records[0]["source_urls"]
        if "arxiv.org/abs" not in url and "example.test" not in url
    ]
    records[0]["source_urls"] = feed_urls
    records[0]["summary"] = f"Earlier note on {item_a}."
    memory.write_text(json.dumps(records), encoding="utf-8")

    opener.arxiv = _atom(item_b)
    second = ScriptedChatModel(
        responses=[
            _tool("arxiv", "d1"),
            _tool("hackernews", "d2"),
            AIMessage(content="Still moving.\n**arXiv feed:**\n", usage_metadata=usage()),
        ]
    )
    result = run_thread(settings=settings, thread_id="batch", model=second, opener=opener)
    assert item_a not in result.answer
    assert item_b in result.answer
    assert "**arXiv feed:**" in result.answer
    saved = json.loads(memory.read_text(encoding="utf-8"))
    assert item_a not in saved[1]["source_urls"]
    assert item_b in saved[1]["source_urls"]


def test_item_urls_come_from_entry_links_and_hn_hits() -> None:
    arxiv = item_urls_from_tool_text(
        "source_url: https://export.arxiv.org/api/query?q=1\n\n"
        '<feed><entry><link href="https://arxiv.org/abs/1v1" rel="alternate"/>'
        '<link href="https://arxiv.org/pdf/1v1" rel="related" title="pdf"/></entry></feed>'
    )
    assert arxiv == ["https://arxiv.org/abs/1v1"]
    swapped = item_urls_from_tool_text(
        "source_url: https://export.arxiv.org/api/query?q=1\n\n"
        '<link rel="alternate" href="https://arxiv.org/abs/2v1" type="text/html"/>'
    )
    assert swapped == ["https://arxiv.org/abs/2v1"]
    stories = item_urls_from_tool_text(
        "source_url: https://hn.algolia.com/api/v1/search_by_date?q=1\n\n"
        + json.dumps(
            {
                "hits": [
                    {"url": "https://example.test/a", "objectID": "1"},
                    {"url": None, "objectID": "42"},
                ]
            }
        )
    )
    assert stories == [
        "https://example.test/a",
        "https://news.ycombinator.com/item?id=42",
    ]


class _Body:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.status = 200

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            return self._payload
        return self._payload[:size]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class _Opener:
    def __init__(self) -> None:
        self.arxiv = b"FEED-BODY-MARKER" + (b"x" * 4_000)
        self.hn = b"hn-feed"

    def __call__(self, request, timeout):  # type: ignore[no-untyped-def]
        payload = self.arxiv if "arxiv.org" in request.full_url else self.hn
        return _Body(payload)


def _tool(feed_id: str, call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "read_public_feed",
                "args": {"feed_id": feed_id},
                "id": call_id,
                "type": "tool_call",
            }
        ],
        usage_metadata=usage(),
    )


def _atom(url: str) -> bytes:
    xml = (
        "<feed><entry>"
        f'<link href="{url}" rel="alternate" type="text/html"/>'
        "</entry></feed>"
    )
    return xml.encode()


def _hn(url: str) -> bytes:
    return json.dumps({"hits": [{"url": url, "objectID": "9"}]}).encode()


def _blob(messages: list[object]) -> str:
    parts: list[str] = []
    for message in messages:
        content = getattr(message, "content", message)
        if isinstance(content, str):
            parts.append(content)
        else:
            parts.append(json.dumps(content, default=str))
    return "\n".join(parts)


def _request(messages: list[object]) -> object:
    from types import SimpleNamespace

    return SimpleNamespace(system_message=None, messages=messages, tools=[])


def _grow_signatures(messages: list[object]) -> list[object]:
    grown: list[object] = []
    for message in messages:
        content = getattr(message, "content", None)
        if not isinstance(content, list):
            grown.append(message)
            continue
        blocks = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "thinking":
                blocks.append({**block, "signature": "s" * 80_000})
            else:
                blocks.append(block)
        grown.append(AIMessage(content=blocks, tool_calls=getattr(message, "tool_calls", [])))
    return grown
