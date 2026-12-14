"""SQLite checkpoint resume after a simulated interruption. No network and no live model."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Self

import pytest
from langchain_core.messages import AIMessage
from langgraph.types import Command

from poc_agent.agent import build_agent, open_checkpointer
from poc_agent.feeds import PUBLIC_FEEDS
from poc_agent.guard import CostCeilingError, CostGuard
from poc_agent.ledger import Ledger
from tests.fakes import ScriptedChatModel, make_settings, usage


def _configured_middleware(agent: object) -> set[str]:
    """Middleware instances installed on the compiled agent, by their ``.name``."""
    names: set[str] = set()
    seen: set[int] = set()
    model_node = agent.builder.nodes["model"].runnable.func  # type: ignore[attr-defined]
    handler = None
    for name, cell in zip(model_node.__code__.co_freevars, model_node.__closure__, strict=True):
        if name == "wrap_model_call_handler":
            handler = cell.cell_contents

    def walk(obj: object, depth: int = 0) -> None:
        if obj is None or id(obj) in seen or depth > 12:
            return
        seen.add(id(obj))
        owner = getattr(obj, "__self__", None)
        if owner is not None and hasattr(owner, "name"):
            names.add(owner.name)
        closure = getattr(obj, "__closure__", None)
        if not closure:
            return
        for cell in closure:
            try:
                walk(cell.cell_contents, depth + 1)
            except ValueError:
                continue

    walk(handler)
    for spec in agent.builder.nodes.values():  # type: ignore[attr-defined]
        runnable = getattr(spec, "runnable", None)
        for attr in ("func", "afunc"):
            bound = getattr(runnable, attr, None)
            owner = getattr(bound, "__self__", None)
            if owner is not None and hasattr(owner, "name"):
                names.add(owner.name)
    return names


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
        self.calls: list[tuple[str, str]] = []

    def __call__(self, request, timeout):  # type: ignore[no-untyped-def]
        self.calls.append((request.get_method(), request.full_url))
        return _Body(b"<entry>Persistent agents paper</entry>")


def test_thread_resumes_after_an_interruption_without_replaying_the_model(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    opener = _Opener()
    database = tmp_path / "checkpoints.sqlite"
    config = {"configurable": {"thread_id": "thread-1"}, "recursion_limit": 50}
    first = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_public_feed",
                        "args": {"feed_id": "arxiv"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
                usage_metadata=usage(),
            )
        ]
    )
    guard1 = CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id="thread-1",
        invocation_id="before-interrupt",
    )
    with open_checkpointer(database) as checkpointer:
        agent = build_agent(
            settings=settings,
            guard=guard1,
            checkpointer=checkpointer,
            model=first,
            opener=opener,
            interrupt_on={"read_public_feed": True},
        )
        paused = agent.invoke(
            {"messages": [{"role": "user", "content": "summarize recent news"}]},
            config,
        )

    assert "__interrupt__" in paused
    assert opener.calls == []
    assert len(first.calls) == 1
    assert ledger.call_count() == 1
    with sqlite3.connect(database) as connection:
        threads = connection.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()
    assert ("thread-1",) in threads

    second = ScriptedChatModel(
        responses=[
            AIMessage(
                content="Persistent agents, source https://export.arxiv.org/",
                usage_metadata=usage(input_tokens=120, output_tokens=30),
            )
        ]
    )
    guard2 = CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id="thread-1",
        invocation_id="after-resume",
    )
    with open_checkpointer(database) as checkpointer:
        agent = build_agent(
            settings=settings,
            guard=guard2,
            checkpointer=checkpointer,
            model=second,
            opener=opener,
            interrupt_on={"read_public_feed": True},
        )
        finished = agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config)

    assert opener.calls == [("GET", PUBLIC_FEEDS["arxiv"]["url"])]
    assert len(first.calls) == 1
    assert len(second.calls) == 1
    assert ledger.call_count() == 2
    tool_calls = [
        message
        for message in finished["messages"]
        if isinstance(message, AIMessage) and message.tool_calls
    ]
    assert len(tool_calls) == 1
    assert finished["messages"][-1].content.startswith("Persistent agents")
    offered = {name for names in first.seen_tools for name in names}
    assert offered == {"read_public_feed"}
    middleware = _configured_middleware(agent)
    assert "CostGuardMiddleware" in middleware
    assert "SummarizationMiddleware" not in middleware


def test_guard_stops_before_the_model_is_called(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    ledger.record_call(
        thread_id="old",
        invocation_id="old",
        model="claude-haiku-5-5",
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_write_other_tokens=0,
        cost_usd=Decimal(45),
        estimated=False,
        langsmith_run_id=None,
    )
    model = ScriptedChatModel(
        responses=[AIMessage(content="should not run", usage_metadata=usage())]
    )
    guard = CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id="thread-1",
        invocation_id="blocked",
    )
    with open_checkpointer(tmp_path / "checkpoints.sqlite") as checkpointer:
        agent = build_agent(
            settings=settings,
            guard=guard,
            checkpointer=checkpointer,
            model=model,
        )
        with pytest.raises(CostCeilingError):
            agent.invoke(
                {"messages": [{"role": "user", "content": "summarize"}]},
                {"configurable": {"thread_id": "thread-1"}},
            )
    assert model.calls == []
    assert ledger.call_count() == 1
