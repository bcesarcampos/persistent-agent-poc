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
