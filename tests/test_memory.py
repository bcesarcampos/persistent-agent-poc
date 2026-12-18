"""Cross-thread file memory. No network and no live model."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Self

from langchain_core.messages import AIMessage

from poc_agent.config import Settings
from poc_agent.feeds import PUBLIC_FEEDS
from poc_agent.memory import memory_path
from poc_agent.schedule import content_hash, tick
from tests.fakes import ScriptedChatModel, make_settings, usage

REPO_ROOT = Path(__file__).resolve().parents[1]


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
        self.bodies = {"arxiv": b"alpha-feed", "hackernews": b"hn-feed"}

    def __call__(self, request, timeout):  # type: ignore[no-untyped-def]
        feed = "arxiv" if "arxiv.org" in request.full_url else "hackernews"
        return _Body(self.bodies[feed])


def _tool(feed_id: str, call_id: str, input_tokens: int, output_tokens: int) -> AIMessage:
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
        usage_metadata=usage(input_tokens, output_tokens),
    )


def _paid_model() -> ScriptedChatModel:
    return ScriptedChatModel(
        responses=[
            _tool("arxiv", "c1", 100, 20),
            _tool("hackernews", "c2", 110, 21),
            AIMessage(content="Persistent agents summary.", usage_metadata=usage(120, 22)),
        ]
    )


def test_paid_tick_writes_reported_memory(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    result = tick(
        settings=settings,
        thread_id="alpha",
        model=_paid_model(),
        opener=opener,
    )
    path = tmp_path / "memory" / "reported.json"
    assert path.is_file()
    records = json.loads(path.read_text(encoding="utf-8"))
    assert len(records) == 1
    record = records[0]
    assert record["thread_id"] == "alpha"
    assert record["summary"] == "Persistent agents summary."
    assert record["created_at"]
    assert Path(record["output_path"]) == result.output_path
    expected = {
        feed_id: content_hash(feed_id, opener=_Opener())
        for feed_id in ("arxiv", "hackernews")
    }
    assert record["feeds"] == expected
    assert PUBLIC_FEEDS["arxiv"]["url"] in record["source_urls"]
    assert PUBLIC_FEEDS["hackernews"]["url"] in record["source_urls"]


def test_later_thread_omits_stored_source_urls(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    alpha = _paid_model()
    tick(settings=settings, thread_id="alpha", model=alpha, opener=opener)
    arxiv_url = PUBLIC_FEEDS["arxiv"]["url"]
    opener.bodies["arxiv"] = b"alpha-feed-changed"
    beta = ScriptedChatModel(
        responses=[
            AIMessage(
                content=f"Repeat {arxiv_url} in the new summary.",
                usage_metadata=usage(),
            )
        ]
    )
    result = tick(settings=settings, thread_id="beta", model=beta, opener=opener)
    written = result.output_path.read_text(encoding="utf-8")
    records = json.loads((tmp_path / "memory" / "reported.json").read_text(encoding="utf-8"))
    summary = records[-1]["summary"]
    assert records[-1]["thread_id"] == "beta"
    assert arxiv_url not in summary
    assert arxiv_url not in written
    assert "previously reported" not in summary.lower()
    assert "previously reported" not in written.lower()
    assert any(arxiv_url in record["source_urls"] for record in records)
    offered = {name for names in beta.seen_tools for name in names}
    assert offered == {"read_public_feed"}
    alpha_tools = {name for names in alpha.seen_tools for name in names}
    assert alpha_tools == {"read_public_feed"}


def test_reported_json_is_replaced_atomically(tmp_path, monkeypatch) -> None:
    import os

    from poc_agent.memory import append_report

    replaced: dict[str, Path] = {}
    real_replace = os.replace

    def spy(src: str, dst: str) -> None:
        replaced["src"] = Path(src)
        replaced["dst"] = Path(dst)
        assert Path(src).is_file()
        real_replace(src, dst)

    monkeypatch.setattr("poc_agent.memory.os.replace", spy)
    path = append_report(
        tmp_path,
        thread_id="alpha",
        feeds={"arxiv": "hash"},
        source_urls=["https://example.test/one"],
        summary="Persistent agents.",
        output_path=tmp_path / "summary.md",
    )
    assert replaced["dst"] == path
    assert replaced["src"] != path
    assert not replaced["src"].exists()
    assert json.loads(path.read_text(encoding="utf-8"))[0]["summary"] == "Persistent agents."


def test_omitting_a_reported_feed_url_drops_the_dangling_feed_line_and_keeps_item_links() -> None:
    from poc_agent.memory import append_missing_item_urls, strip_reported_urls

    feed = "https://export.arxiv.org/api/query?search_query=all"
    old_item = "https://arxiv.org/abs/1111.11111v1"
    new_item = "https://arxiv.org/abs/2222.22222v1"
    raw = "\n".join(
        [
            "arXiv feed: " + feed,
            "- **HN feed:** " + "https://hn.algolia.com/api/v1/search_by_date?query=x",
            f"- {old_item}",
            f"Paper still in the summary: {new_item}",
            "feedback: kept because it is not a feed label",
        ]
    )
    reported = [feed, "https://hn.algolia.com/api/v1/search_by_date?query=x", old_item]
    cleaned = strip_reported_urls(raw, reported)
    assert feed not in cleaned
    assert "hn.algolia.com" not in cleaned
    assert old_item not in cleaned
    assert new_item in cleaned
    assert "feedback: kept because it is not a feed label" in cleaned
    dangling = ("feed:", "feed:**")
    assert not any(line.strip().lower().endswith(dangling) for line in cleaned.splitlines())
    assert not any(line.strip() in {"-", "*", "+"} for line in cleaned.splitlines())
    appended = append_missing_item_urls(cleaned, [old_item, new_item, "https://example.test/story"], reported)
    assert old_item not in appended
    assert appended.count(new_item) == 1
    assert "https://example.test/story" in appended


def test_feed_heading_stays_when_no_url_was_stripped_from_that_line() -> None:
    from poc_agent.memory import strip_reported_urls

    feed = "https://export.arxiv.org/api/query?search_query=all"
    item = "https://arxiv.org/abs/3333.33333v1"
    raw = "\n".join(
        [
            "**arXiv feed:**",
            f"- {item}",
            f"arXiv feed: {feed}",
            f"- {feed}",
            "- ",
        ]
    )
    cleaned = strip_reported_urls(raw, [feed])
    assert "**arXiv feed:**" in cleaned.splitlines()
    assert item in cleaned
    assert feed not in cleaned
    # The empty bullet that never held the feed URL is left alone.
    assert any(line.strip() == "-" for line in cleaned.splitlines())
    # The bullet whose only content was the removed URL is gone.
    assert sum(line.strip() == "-" for line in cleaned.splitlines()) == 1


def test_appended_item_link_is_labeled_not_an_orphan_bullet() -> None:
    from poc_agent.memory import append_missing_item_urls

    url = "https://arxiv.org/abs/2611.32017v1"
    summary = "Learning Agent States for Latent Action Modeling studies video latents."
    appended = append_missing_item_urls(summary, [url], [])
    assert appended.index(summary) < appended.index(url)
    assert f"- Item link: {url}" in appended
    assert "Item links from this fetch that were not placed inline above:" in appended
    assert f"\n- {url}\n" not in f"\n{appended}\n"
    assert append_missing_item_urls(f"Already inline {url}.", [url], []) == f"Already inline {url}."


def test_summary_urls_are_omitted_even_when_they_were_not_stored_as_sources(tmp_path) -> None:
    from poc_agent.memory import (
        append_missing_item_urls,
        append_report,
        reported_urls_to_omit,
        strip_reported_urls,
    )

    old = "https://arxiv.org/abs/1111.11111v1"
    new = "https://arxiv.org/abs/2222.22222v1"
    feed = "https://export.arxiv.org/api/query?search_query=all"
    append_report(
        tmp_path,
        thread_id="alpha",
        feeds={"arxiv": "hash"},
        source_urls=[feed],
        summary=f"Earlier note on {old}.",
        output_path=tmp_path / "summary.md",
    )
    omitted = reported_urls_to_omit(tmp_path)
    assert old in omitted
    assert feed in omitted
    appended = append_missing_item_urls("Still moving.", [old, new], omitted)
    assert old not in appended
    assert new in appended
    stripped = strip_reported_urls(f"Repeat {old} today.", omitted)
    assert old not in stripped


def test_strip_reported_url_does_not_leave_an_empty_markdown_link() -> None:
    from poc_agent.memory import strip_reported_urls

    url = "https://example.test/already-reported"
    linked = f"See [Persistent agents]({url}) and []({url}) today."
    cleaned = strip_reported_urls(linked, [url])
    assert url not in cleaned
    assert "[Persistent agents]()" not in cleaned
    assert "[]()" not in cleaned
    assert "Persistent agents" in cleaned
    bare = strip_reported_urls(f"See {url} now.", [url])
    assert url not in bare
    assert bare.startswith("See ")


class _ContentBlock:
    def __init__(self, block_type: str, text: str | None = None, **extra: object) -> None:
        self.type = block_type
        self.text = text
        for key, value in extra.items():
            setattr(self, key, value)


def test_text_blocks_drop_thinking_and_signatures() -> None:
    from poc_agent.agent import _final_answer, _message_text

    content = [
        {"type": "thinking", "thinking": "secret thought", "signature": "sig-value"},
        {"type": "text", "text": "Persistent agents summary."},
    ]
    assert _message_text(content) == "Persistent agents summary."
    joined = [
        {"type": "text", "text": "Hello"},
        {"type": "thinking", "thinking": "secret thought", "signature": "sig-value"},
        {"type": "text", "text": " world"},
    ]
    assert _message_text(joined) == "Hello world"
    answer = _final_answer({"messages": [AIMessage(content=content)]})
    assert answer == "Persistent agents summary."
    assert "sig-value" not in answer
    assert "secret thought" not in answer


def test_string_content_is_unchanged() -> None:
    from poc_agent.agent import _message_text

    raw = "Persistent agents.\nNext line."
    assert _message_text(raw) == raw


def test_content_block_objects_drop_thinking() -> None:
    from poc_agent.agent import _message_text

    content = [
        _ContentBlock("thinking", thinking="", signature="sig-value"),
        _ContentBlock("text", text="Clean summary."),
    ]
    assert _message_text(content) == "Clean summary."
    assert "sig-value" not in _message_text(content)


def test_no_text_block_is_a_missing_summary() -> None:
    from poc_agent.agent import _final_answer, _message_text

    content = [{"type": "thinking", "thinking": "", "signature": "sig-value"}]
    assert _message_text(content) == ""
    assert _final_answer({"messages": [AIMessage(content=content)]}) == ""


def test_old_list_repr_summary_is_missing() -> None:
    from poc_agent.memory import usable_summary

    broken = "[{'type': 'thinking', 'thinking': '', 'signature': 'sig-value'}]"
    assert usable_summary(broken) is None
    assert usable_summary("  " + broken) is None
    assert usable_summary("note 'signature': hidden later") is None
    assert usable_summary("") is None
    assert usable_summary("Persistent agents.") == "Persistent agents."


def test_memory_path_is_under_poc_data_dir_and_gitignored(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    settings = Settings.from_env()
    path = memory_path(settings.data_dir)
    assert path.is_relative_to(tmp_path)
    assert path == tmp_path / "memory" / "reported.json"
    for rel in ("data/", "data/memory/reported.json", "data/schedule.log"):
        completed = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", rel],
            cwd=REPO_ROOT,
            check=False,
        )
        assert completed.returncode == 0, rel
