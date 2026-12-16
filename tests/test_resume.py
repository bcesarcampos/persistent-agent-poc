"""Five forced interruptions resume without repeating a paid ledger row.

No network and no live model. Node names come from the compiled graph.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Self

from langchain_core.messages import AIMessage
from langgraph.types import Command

from poc_agent.agent import build_agent, open_checkpointer
from poc_agent.feeds import PUBLIC_FEEDS
from poc_agent.guard import CostGuard
from poc_agent.ledger import Ledger
from tests.fakes import ScriptedChatModel, make_settings, usage
from tests.test_checkpoint import _configured_middleware

THREAD = "thread-1"
CONFIG = {"configurable": {"thread_id": THREAD}, "recursion_limit": 50}
_APPROVE = Command(resume={"decisions": [{"type": "approve"}]})
_CONTINUE = Command(resume=True)
_USER = {"messages": [{"role": "user", "content": "summarize recent news"}]}
_HITL = {"read_public_feed": True}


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
        self.feeds: list[str] = []

    def __call__(self, request, timeout):  # type: ignore[no-untyped-def]
        feed = "arxiv" if "arxiv.org" in request.full_url else "hackernews"
        self.feeds.append(feed)
        body = b"<entry>arxiv-only</entry>" if feed == "arxiv" else b"<story>hn-only</story>"
        return _Body(body)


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


def _final(input_tokens: int, output_tokens: int) -> AIMessage:
    arxiv = PUBLIC_FEEDS["arxiv"]["url"]
    hackernews = PUBLIC_FEEDS["hackernews"]["url"]
    return AIMessage(
        content=f"Found both. source_url: {arxiv} source_url: {hackernews}",
        usage_metadata=usage(input_tokens, output_tokens),
    )


def _model(responses: list[AIMessage]) -> ScriptedChatModel:
    return ScriptedChatModel(responses=responses)


def _rows(ledger: Ledger) -> list[tuple[Any, ...]]:
    with sqlite3.connect(ledger.path) as connection:
        return connection.execute(
            """
            SELECT invocation_id, model, input_tokens, output_tokens,
                   cache_read_tokens, cache_write_5m_tokens,
                   cache_write_1h_tokens, cache_write_other_tokens, cost_usd
            FROM calls
            ORDER BY id
            """
        ).fetchall()


def _assert_kept(before: list[tuple[Any, ...]], after: list[tuple[Any, ...]], new_rows: int) -> None:
    assert after[: len(before)] == before
    assert len(after) == len(before) + new_rows
    for row in before:
        assert after.count(row) == before.count(row)


def _node(agent: Any, name: str) -> str:
    nodes = set(agent.get_graph().nodes)
    assert name in nodes, sorted(nodes)
    return name


def _assert_guard(agent: Any) -> None:
    middleware = _configured_middleware(agent)
    assert "CostGuardMiddleware" in middleware
    assert "SummarizationMiddleware" not in middleware


def _answer(result: dict[str, Any]) -> str:
    message = result["messages"][-1]
    assert isinstance(message, AIMessage)
    assert not message.tool_calls
    content = message.content
    assert isinstance(content, str)
    return content


@contextmanager
def _agent(
    settings: Any,
    ledger: Ledger,
    opener: _Opener,
    model: ScriptedChatModel,
    invocation_id: str,
    *,
    interrupt_on: dict[str, bool] | None,
) -> Iterator[Any]:
    guard = CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id=THREAD,
        invocation_id=invocation_id,
    )
    with open_checkpointer(settings.data_dir / "checkpoints.sqlite") as checkpointer:
        yield build_agent(
            settings=settings,
            guard=guard,
            checkpointer=checkpointer,
            model=model,
            opener=opener,
            interrupt_on=interrupt_on,
        )


def _invoke(agent: Any, payload: Any, **kwargs: Any) -> Any:
    return agent.invoke(payload, CONFIG, durability="sync", **kwargs)


def test_resume_before_the_first_feed_get(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    opener = _Opener()
    first = _model([_tool("arxiv", "c1", 100, 20)])
    with _agent(settings, ledger, opener, first, "interrupt", interrupt_on=_HITL) as agent:
        paused = _invoke(agent, _USER)
    assert "__interrupt__" in paused
    assert opener.feeds == []
    assert len(first.calls) == 1
    snapshot = _rows(ledger)
    assert len(snapshot) == 1

    resumed = _model([_tool("hackernews", "c2", 130, 25), _final(160, 30)])
    with _agent(settings, ledger, opener, resumed, "resume", interrupt_on=_HITL) as agent:
        _assert_guard(agent)
        mid = _invoke(agent, _APPROVE)
        assert "__interrupt__" in mid
        assert opener.feeds == ["arxiv"]
        assert len(resumed.calls) == 1
        finished = _invoke(agent, _APPROVE)
    assert "__interrupt__" not in finished
    assert opener.feeds == ["arxiv", "hackernews"]
    assert len(first.calls) == 1
    assert len(resumed.calls) == 2
    _assert_kept(snapshot, _rows(ledger), new_rows=2)
    text = _answer(finished)
    assert PUBLIC_FEEDS["arxiv"]["url"] in text
    assert PUBLIC_FEEDS["hackernews"]["url"] in text


def test_resume_after_the_first_feed_and_before_the_next_model_call(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    opener = _Opener()
    first = _model([_tool("arxiv", "c1", 100, 20)])
    with _agent(settings, ledger, opener, first, "interrupt", interrupt_on=None) as agent:
        tools_node = _node(agent, "tools")
        _invoke(agent, _USER, interrupt_after=[tools_node])
        assert agent.get_state(CONFIG).next == (_node(agent, "model"),)
    assert opener.feeds == ["arxiv"]
    assert len(first.calls) == 1
    snapshot = _rows(ledger)
    assert len(snapshot) == 1

    resumed = _model([_tool("hackernews", "c2", 130, 25), _final(160, 30)])
    with _agent(settings, ledger, opener, resumed, "resume", interrupt_on=None) as agent:
        _assert_guard(agent)
        finished = _invoke(agent, _CONTINUE)
    assert opener.feeds == ["arxiv", "hackernews"]
    assert len(first.calls) == 1
    assert len(resumed.calls) == 2
    _assert_kept(snapshot, _rows(ledger), new_rows=2)
    assert PUBLIC_FEEDS["hackernews"]["url"] in _answer(finished)


def test_resume_before_the_second_feed_get(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    opener = _Opener()
    first = _model([_tool("arxiv", "c1", 100, 20)])
    with _agent(settings, ledger, opener, first, "setup", interrupt_on=None) as agent:
        tools_node = _node(agent, "tools")
        _invoke(agent, _USER, interrupt_after=[tools_node])
    second = _model([_tool("hackernews", "c2", 130, 25)])
    with _agent(settings, ledger, opener, second, "interrupt", interrupt_on=None) as agent:
        tools_node = _node(agent, "tools")
        _assert_guard(agent)
        _invoke(agent, _CONTINUE, interrupt_before=[tools_node])
    assert opener.feeds == ["arxiv"]
    assert len(second.calls) == 1
    snapshot = _rows(ledger)
    assert len(snapshot) == 2

    resumed = _model([_final(160, 30)])
    with _agent(settings, ledger, opener, resumed, "resume", interrupt_on=None) as agent:
        _assert_guard(agent)
        finished = _invoke(agent, _CONTINUE)
    assert opener.feeds == ["arxiv", "hackernews"]
    assert len(first.calls) == 1
    assert len(second.calls) == 1
    assert len(resumed.calls) == 1
    _assert_kept(snapshot, _rows(ledger), new_rows=1)
    assert PUBLIC_FEEDS["arxiv"]["url"] in _answer(finished)


def test_resume_after_both_feeds_and_before_the_summary_model_call(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    opener = _Opener()
    first = _model([_tool("arxiv", "c1", 100, 20)])
    with _agent(settings, ledger, opener, first, "setup", interrupt_on=None) as agent:
        tools_node = _node(agent, "tools")
        _invoke(agent, _USER, interrupt_after=[tools_node])
    second = _model([_tool("hackernews", "c2", 130, 25)])
    with _agent(settings, ledger, opener, second, "interrupt", interrupt_on=None) as agent:
        tools_node = _node(agent, "tools")
        _assert_guard(agent)
        _invoke(agent, _CONTINUE, interrupt_after=[tools_node])
    assert opener.feeds == ["arxiv", "hackernews"]
    assert len(second.calls) == 1
    snapshot = _rows(ledger)
    assert len(snapshot) == 2

    resumed = _model([_final(160, 30)])
    with _agent(settings, ledger, opener, resumed, "resume", interrupt_on=None) as agent:
        _assert_guard(agent)
        _node(agent, "model")
        finished = _invoke(agent, _CONTINUE)
    assert opener.feeds == ["arxiv", "hackernews"]
    assert len(first.calls) == 1
    assert len(second.calls) == 1
    assert len(resumed.calls) == 1
    _assert_kept(snapshot, _rows(ledger), new_rows=1)
    text = _answer(finished)
    assert PUBLIC_FEEDS["arxiv"]["url"] in text
    assert PUBLIC_FEEDS["hackernews"]["url"] in text


def test_second_interrupt_after_one_new_model_call_then_summary(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    opener = _Opener()
    first = _model([_tool("arxiv", "c1", 100, 20)])
    with _agent(settings, ledger, opener, first, "interrupt", interrupt_on=_HITL) as agent:
        paused = _invoke(agent, _USER)
    assert "__interrupt__" in paused
    assert opener.feeds == []
    assert len(first.calls) == 1

    second = _model([_tool("hackernews", "c2", 130, 25)])
    with _agent(settings, ledger, opener, second, "resume-1", interrupt_on=_HITL) as agent:
        model_node = _node(agent, "model")
        _assert_guard(agent)
        _invoke(agent, _APPROVE, interrupt_after=[model_node])
    assert opener.feeds == ["arxiv"]
    assert len(first.calls) == 1
    assert len(second.calls) == 1
    snapshot = _rows(ledger)
    assert len(snapshot) == 2
    assert snapshot[0][0] == "interrupt"
    assert snapshot[1][0] == "resume-1"

    third = _model([_final(160, 30)])
    with _agent(settings, ledger, opener, third, "resume-2", interrupt_on=_HITL) as agent:
        _assert_guard(agent)
        finished = _invoke(agent, _APPROVE)
    assert "__interrupt__" not in finished
    assert opener.feeds == ["arxiv", "hackernews"]
    assert len(first.calls) == 1
    assert len(second.calls) == 1
    assert len(third.calls) == 1
    _assert_kept(snapshot, _rows(ledger), new_rows=1)
    text = _answer(finished)
    assert PUBLIC_FEEDS["arxiv"]["url"] in text
    assert PUBLIC_FEEDS["hackernews"]["url"] in text


def write_resume_results(data_dir: Path, points: list[dict[str, object]]) -> Path:
    """Write the evidence file ``poc-agent report`` knows how to read."""
    path = data_dir / "resume_results.json"
    path.write_text(json.dumps({"points": points}, indent=2) + "\n", encoding="utf-8")
    return path


def test_full_resume_run_writes_resume_results(tmp_path: Path) -> None:
    """A full 5/5 run records five passing points with no repeated paid step."""
    points = (
        ("before-first-get", test_resume_before_the_first_feed_get),
        (
            "after-first-feed-before-next-model-call",
            test_resume_after_the_first_feed_and_before_the_next_model_call,
        ),
        ("before-second-get", test_resume_before_the_second_feed_get),
        (
            "after-both-feeds-before-summary",
            test_resume_after_both_feeds_and_before_the_summary_model_call,
        ),
        (
            "second-interrupt-then-summary",
            test_second_interrupt_after_one_new_model_call_then_summary,
        ),
    )
    recorded: list[dict[str, object]] = []
    for name, case in points:
        case(tmp_path / name)
        recorded.append({"name": name, "passed": True, "repeated_paid_steps": 0})
    path = write_resume_results(tmp_path, recorded)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert path == tmp_path / "resume_results.json"
    assert [item["name"] for item in payload["points"]] == [name for name, _case in points]
    assert len(payload["points"]) == 5
    assert all(
        item["passed"] is True and item["repeated_paid_steps"] == 0 for item in payload["points"]
    )
