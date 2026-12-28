"""Read-only research watcher on Deep Agents, with a SQLite checkpointer.

The compiled agent is offered one tool, ``read_public_feed``, which HTTP GETs
a fixed list of public feeds. Deep Agents' built-in filesystem tools include
writes and a shell; those are not registered. ``read_file`` still has to exist
on the filesystem middleware because that library requires it, and a harness
profile hides it from the model along with every mutating built-in.

Checkpoint state is keyed by ``thread_id`` in a SQLite database under the data
directory. A later ``poc-agent run --thread`` on the same id continues that
thread instead of starting a blank conversation.

After a paid run the harness writes file memory under ``data/memory/``. That
write is not a model tool. A later run omits source URLs already stored there
and keeps item links that are not stored yet. Before each model call, turns
older than the latest user message are compacted so a long shared thread
stays under the input cap. The window is sized against the turn's opening
user message only, so later tool results cannot shrink the prefix that
thinking signatures are bound to. A kept earlier summary is labeled as the
result of a live fetch whose tool body was omitted. The checkpoint itself is
left intact for resume.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain.agents.middleware.types import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Checkpointer

from poc_agent.config import Settings, validate_thread_id
from poc_agent.feeds import Opener, build_feed_tool, item_urls_from_tool_text
from poc_agent.guard import (
    CostCeilingError,
    CostGuard,
    approximate_request_tokens,
    approximate_text_tokens,
    prepared_request_tokens,
)
from poc_agent.ledger import Ledger
from poc_agent.memory import (
    append_missing_item_urls,
    append_report,
    model_input,
    reported_urls_to_omit,
    source_urls_from_text,
    stored_source_urls,
    strip_reported_urls,
)
from poc_agent.pricing import (
    TokenUsage,
    UnknownModelError,
    ensure_model_allowed,
    format_usd,
)
from poc_agent.tracing import reconcile_invocation

DEFAULT_JOB = "summarize recent news on persistent AI agents with sources"
SMOKE_PROMPT = "Reply with the single word ok."
SMOKE_THREAD = "smoke"

_HIDDEN_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "delete",
        "execute",
        "task",
        "ls",
        "glob",
        "grep",
        "read_file",
    }
)
_PROFILE_READY = False
# History plus the opening user message stay at or below this fraction of
# POC_MAX_INPUT_TOKENS. 3/5 of the default 100_000 cap is 60_000. Tool results
# that arrive later in the turn are not part of that sizing, so every model
# call in the turn sends the same prior-turn prefix.
_HISTORY_BUDGET_NUMERATOR = 3
_HISTORY_BUDGET_DENOMINATOR = 5
# Compaction drops tool messages. Without this note the model treats the
# remaining summary as an answer that never fetched, and tells the reader
# to disregard it.
_COMPACTED_HISTORY_NOTE = (
    "Note about earlier turns: each summary below was written after live "
    "read_public_feed calls. Those tool bodies were omitted from this request "
    "to stay within the context budget. The missing tool messages are not "
    "evidence that those ticks skipped fetching. Do not tell the reader to "
    "disregard those summaries, and do not describe them as answers written "
    "without fetching."
)
_COMPACTED_SUMMARY_PREFIX = (
    "[Earlier tick: live read_public_feed calls ran. Their tool bodies were "
    "omitted from this request to stay within the context budget. The missing "
    "tool messages are not evidence that this tick skipped fetching. "
    "Do not tell the reader to disregard this summary.]\n\n"
)


class MissingCredentialError(RuntimeError):
    """A live run was started without ``ANTHROPIC_API_KEY``."""


@dataclass(frozen=True)
class RunResult:
    """Local artifacts from one invocation."""

    thread_id: str
    output_path: Path
    answer: str
    invocation_cost_usd: str
    total_spent_usd: str
    reconciliation_status: str
    feed_failures: tuple[str, ...] = ()


@dataclass(frozen=True)
class SmokeResult:
    """One short live completion used to verify the key and the guard."""

    text: str
    cost_usd: str
    total_spent_usd: str


class CostGuardMiddleware(AgentMiddleware):
    """Check the cost guard before each model call and record the call after it.

    The check runs on a compacted copy of the thread. Older turns keep their
    visible summary, not their feed bodies or thinking blocks. The checkpoint
    is unchanged, so a resume still has the full turn.
    """

    def __init__(self, guard: CostGuard, *, configured_model: str) -> None:
        self.guard = guard
        self.configured_model = configured_model
        self.tools = []

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Any,
    ) -> Any:
        request = self._prepare(request)
        self._before(request)
        response = handler(request)
        self._record(response)
        return response

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Any,
    ) -> Any:
        request = self._prepare(request)
        self._before(request)
        response = await handler(request)
        self._record(response)
        return response

    def _prepare(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        budget = history_input_budget(self.guard.settings.max_input_tokens)
        overhead = approximate_request_tokens(request.override(messages=[]))
        bounded = bound_model_messages(
            list(request.messages),
            overhead_tokens=overhead,
            budget=budget,
        )
        if len(bounded) == len(request.messages) and all(
            left is right for left, right in zip(bounded, request.messages, strict=True)
        ):
            return request
        return request.override(messages=bounded)

    def _before(self, request: ModelRequest[Any]) -> None:
        self.guard.enforce_input_cap(approximate_request_tokens(request))
        self.guard.check_before_model_call(self.configured_model)

    def _record(self, response: ModelResponse[Any] | AIMessage | Any) -> None:
        for message in _ai_messages(response):
            usage = _usage_from_message(message)
            response_model = None
            metadata = getattr(message, "response_metadata", None) or {}
            if isinstance(metadata, dict):
                name = metadata.get("model_name") or metadata.get("model")
                if isinstance(name, str) and name:
                    response_model = name
            self.guard.record_model_call(
                configured_model=self.configured_model,
                response_model=response_model,
                usage=usage,
            )


def build_agent(
    *,
    settings: Settings,
    guard: CostGuard,
    checkpointer: Checkpointer,
    model: Any | None = None,
    opener: Opener | None = None,
    interrupt_on: dict[str, bool] | None = None,
) -> Any:
    """Compile the research agent.

    ``model`` is a stub in tests. When it is omitted, the agent uses
    ``ChatAnthropic`` with ``settings.anthropic_model``.
    """
    _allow_model(settings)
    _install_read_only_profile()
    if model is None:
        model = _anthropic_model(settings)

    from deepagents import FilesystemMiddleware, create_deep_agent
    from deepagents.backends import StateBackend

    backend = StateBackend()
    # read_file is the only filesystem tool the middleware will construct.
    # The harness profile then hides it. write_file, edit_file, delete, and
    # execute are never constructed.
    filesystem = FilesystemMiddleware(backend=backend, tools=["read_file"])
    return create_deep_agent(
        model=model,
        tools=[build_feed_tool(opener)],
        system_prompt=load_instructions(),
        middleware=[filesystem, CostGuardMiddleware(guard, configured_model=settings.anthropic_model)],
        backend=backend,
        interrupt_on=interrupt_on,
        checkpointer=checkpointer,
        name="poc-research-watcher",
    )


def run_thread(
    *,
    settings: Settings,
    thread_id: str,
    job: str = DEFAULT_JOB,
    model: Any | None = None,
    opener: Opener | None = None,
    interrupt_on: dict[str, bool] | None = None,
    feed_hashes: Mapping[str, str] | None = None,
) -> RunResult:
    """Check the guard, run one turn on ``thread_id``, and write a local summary.

    When file memory already lists source URLs, those URLs are named in the
    model input and then removed from the summary that is written. The memory
    file keeps them. ``feed_hashes`` is the tick's pre-model digest map.

    Raises:
        CostCeilingError: The guard stopped the run before a model call.
        MissingCredentialError: A live model was required and no API key is set.
        UnknownModelError: The configured model is not in the price table.
        ConfigError: ``thread_id`` is not a safe path component.
    """
    validate_thread_id(thread_id)
    _allow_model(settings)
    ledger = Ledger(settings.data_dir / "cost_ledger.sqlite")
    invocation_id = uuid4().hex
    guard = CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id=thread_id,
        invocation_id=invocation_id,
    )
    # Stop on the ceiling before asking for a key, so an over-budget run
    # reports the cost alert even when the key is absent.
    guard.check_before_model_call(settings.anthropic_model)
    if model is None and not settings.anthropic_api_key:
        raise MissingCredentialError(
            "ANTHROPIC_API_KEY is not set. Add it to the environment or to .env (which is gitignored)."
        )
    with open_checkpointer(settings.data_dir / "checkpoints.sqlite") as checkpointer:
        agent = build_agent(
            settings=settings,
            guard=guard,
            checkpointer=checkpointer,
            model=model,
            opener=opener,
            interrupt_on=interrupt_on,
        )
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": 50,
        }
        stored_urls = stored_source_urls(settings.data_dir)
        omitted_urls = reported_urls_to_omit(settings.data_dir)
        result = agent.invoke(
            {"messages": [{"role": "user", "content": model_input(job, stored_urls)}]},
            config,
        )
    feed_failures = _feed_failures(result)
    answer = strip_reported_urls(_final_answer(result), omitted_urls)
    answer = append_missing_item_urls(answer, _item_urls(result), omitted_urls)
    output_path = _write_output(
        settings.data_dir,
        thread_id=thread_id,
        job=job,
        answer=answer,
        invocation_cost=guard.run_spent,
        total_spent=ledger.total_usd(),
    )
    append_report(
        settings.data_dir,
        thread_id=thread_id,
        feeds=dict(feed_hashes or {}),
        source_urls=_source_urls(result),
        summary=answer,
        output_path=output_path,
    )
    reconciliation = reconcile_invocation(
        root_run_id=guard.langsmith_root_run_id,
        local_cost=guard.run_spent,
        child_run_ids=guard.langsmith_child_run_ids,
    )
    ledger.record_reconciliation(
        thread_id=thread_id,
        invocation_id=invocation_id,
        langsmith_run_id=guard.langsmith_root_run_id,
        local_cost_usd=reconciliation.local_cost_usd,
        langsmith_cost_usd=reconciliation.langsmith_cost_usd,
        status=reconciliation.status,
        detail=reconciliation.detail,
    )
    return RunResult(
        thread_id=thread_id,
        output_path=output_path,
        answer=answer,
        invocation_cost_usd=format_usd(guard.run_spent),
        total_spent_usd=format_usd(ledger.total_usd()),
        reconciliation_status=reconciliation.status,
        feed_failures=feed_failures,
    )


@contextmanager
def open_checkpointer(path: Path) -> Iterator[SqliteSaver]:
    """Open a SQLite checkpointer, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), check_same_thread=False)
    try:
        yield SqliteSaver(connection)
    finally:
        connection.close()


def load_instructions() -> str:
    """Read ``instructions.md`` from the repository root."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "instructions.md"
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip()
    raise FileNotFoundError("instructions.md was not found")


def _install_read_only_profile() -> None:
    """Hide Deep Agents' mutating tools and the general-purpose subagent.

    Registered on the ``anthropic`` provider key so every Claude model used by
    this process inherits it. Tool exclusion is not the only control: the
    filesystem middleware is also constructed with ``tools=["read_file"]``.
    """
    global _PROFILE_READY
    if _PROFILE_READY:
        return
    from deepagents import (
        GeneralPurposeSubagentProfile,
        HarnessProfile,
        register_harness_profile,
    )

    register_harness_profile(
        "anthropic",
        HarnessProfile(
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            excluded_tools=_HIDDEN_TOOLS,
            # Summarization calls the model on its own and would skip the cost guard.
            excluded_middleware=frozenset({"SummarizationMiddleware"}),
        ),
    )
    _PROFILE_READY = True


def _anthropic_model(settings: Settings) -> Any:
    from langchain_anthropic import ChatAnthropic

    # Sampling params are omitted. Haiku 5.5 rejects them as a breaking API
    # error, and langchain-anthropic 1.9.1 would still forward temperature=0
    # in extra_body. Sonnet 5.5 raises ValueError locally for temperature != 1.
    return ChatAnthropic(
        model=settings.anthropic_model,
        max_tokens=settings.max_output_tokens,
        max_retries=0,
        timeout=60,
    )


def smoke_call(settings: Settings) -> SmokeResult:
    """Make one short live completion through the cost guard.

    This does not run the research agent or fetch feeds. It checks the
    allowlist and the ceiling, then asks the configured model to reply with
    a single word. Requires ``ANTHROPIC_API_KEY``.
    """
    _allow_model(settings)
    if not settings.anthropic_api_key:
        raise MissingCredentialError(
            "ANTHROPIC_API_KEY is not set. Add it to the environment or to .env (which is gitignored)."
        )
    ledger = Ledger(settings.data_dir / "cost_ledger.sqlite")
    invocation_id = uuid4().hex
    guard = CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id=SMOKE_THREAD,
        invocation_id=invocation_id,
    )
    guard.enforce_input_cap(approximate_text_tokens(SMOKE_PROMPT))
    guard.check_before_model_call(settings.anthropic_model)
    message = _anthropic_model(settings).invoke(SMOKE_PROMPT)
    usage = _usage_from_message(message) if isinstance(message, AIMessage) else None
    recorded = guard.record_model_call(
        configured_model=settings.anthropic_model,
        response_model=None,
        usage=usage,
    )
    if isinstance(message, AIMessage):
        text = _message_text(message.content)
    else:
        text = str(message)
    return SmokeResult(
        text=text,
        cost_usd=format_usd(recorded.cost_usd),
        total_spent_usd=format_usd(ledger.total_usd()),
    )


def _allow_model(settings: Settings) -> None:
    ensure_model_allowed(
        settings.anthropic_model,
        ceiling=settings.cost_ceiling_usd,
        stop_ratio=settings.stop_ratio,
        max_input_tokens=settings.max_input_tokens,
        max_output_tokens=settings.max_output_tokens,
    )


def _ai_messages(response: Any) -> list[AIMessage]:
    if isinstance(response, AIMessage):
        return [response]
    model_response = getattr(response, "model_response", None)
    if model_response is not None:
        response = model_response
    result = getattr(response, "result", None)
    if not isinstance(result, list):
        return []
    return [message for message in result if isinstance(message, AIMessage)]


def _usage_from_message(message: AIMessage) -> TokenUsage | None:
    usage = getattr(message, "usage_metadata", None)
    if not usage:
        return None
    details = usage.get("input_token_details") or {}
    return TokenUsage(
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        cache_read_tokens=int(details.get("cache_read") or 0),
        cache_write_5m_tokens=int(details.get("ephemeral_5m_input_tokens") or 0),
        cache_write_1h_tokens=int(details.get("ephemeral_1h_input_tokens") or 0),
        cache_write_other_tokens=int(details.get("cache_creation") or 0),
    )


def _feed_failures(result: dict[str, Any]) -> tuple[str, ...]:
    """Tool errors from ``read_public_feed``. The tool returns ``Error: ...``."""
    found: list[str] = []
    for message in result.get("messages") or []:
        if not isinstance(message, ToolMessage):
            continue
        content = message.content
        text = content if isinstance(content, str) else str(content)
        if text.startswith("Error:") and text not in found:
            found.append(text)
    return tuple(found)


def _current_tick_messages(messages: list[Any]) -> list[Any]:
    """Messages from the latest user turn through the end of ``messages``.

    Earlier ticks stay in the checkpoint. Their tool results are not this
    tick's sources. When the thread has no user message, every message is
    part of the only turn.
    """
    if not any(_is_human(message) for message in messages):
        return list(messages)
    return list(messages[_last_human_index(messages) :])


def _tool_texts(messages: list[Any]) -> list[str]:
    found: list[str] = []
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        content = message.content
        found.append(content if isinstance(content, str) else str(content))
    return found


def _urls_from_tool_texts(texts: list[str], *, items_only: bool) -> list[str]:
    found: list[str] = []
    for text in texts:
        urls = item_urls_from_tool_text(text)
        if not items_only:
            urls = [*source_urls_from_text(text), *urls]
        for url in urls:
            if url not in found:
                found.append(url)
    return found


def _source_urls(result: dict[str, Any]) -> list[str]:
    """Feed endpoints and item links from this tick's tool messages."""
    messages = _current_tick_messages(result.get("messages") or [])
    return _urls_from_tool_texts(_tool_texts(messages), items_only=False)


def _item_urls(result: dict[str, Any]) -> list[str]:
    """Item links from this tick's tool messages. Feed endpoints are not included."""
    messages = _current_tick_messages(result.get("messages") or [])
    return _urls_from_tool_texts(_tool_texts(messages), items_only=True)


def history_input_budget(max_input_tokens: int) -> int:
    """Character budget for compacted history plus the opening user message.

    The current turn is never trimmed. Older turns are compacted until history
    and that opening message fit here. Three fifths of the default 100_000 cap
    is 60_000, which leaves room under the input cap for two feed bodies and
    thinking on later calls of the same turn.
    """
    if max_input_tokens < 1:
        return 1
    return max(1, (max_input_tokens * _HISTORY_BUDGET_NUMERATOR) // _HISTORY_BUDGET_DENOMINATOR)


def bound_model_messages(
    messages: list[Any],
    *,
    overhead_tokens: int,
    budget: int,
) -> list[Any]:
    """Keep the current turn and as many newer prior summaries as fit.

    Prior turns drop their tool results and thinking blocks. The visible user
    text and the last assistant summary stay, newest first, until the
    estimated request is within ``budget``. The estimate uses the turn's
    opening human message only: tool results and thinking blocks that arrive
    later must not change which prior turns are sent. Anthropic binds each
    thinking signature to the request prefix, so a prefix that shrinks
    between two calls of one turn is a 400. A kept prior turn is labeled as
    a real ``read_public_feed`` result whose tool body was omitted, so a later
    tick does not treat that summary as a fetch that never happened. The
    current turn (the last human message and everything after it) is kept
    whole so an in-progress tool loop and a resume can finish. File memory,
    not this window, is the cross-tick record of every reported source.
    """
    start = _last_human_index(messages)
    current = list(messages[start:])
    # Size the window against the opening user message only. Tool results and
    # thinking blocks that arrive later in the turn must not change which prior
    # turns are sent: the API binds each thinking signature to the request
    # prefix, so a prefix that shrinks between two calls of one turn is a 400.
    anchor = list(messages[start : start + 1])
    selected: list[Any] = []
    for turn in reversed(_prior_turns(messages[:start])):
        candidate = list(turn) + selected
        estimate = prepared_request_tokens(
            overhead_tokens,
            _frame_compacted_history(candidate) + anchor,
        )
        if estimate > budget:
            break
        selected = candidate
    return _frame_compacted_history(selected) + current


def _last_human_index(messages: list[Any]) -> int:
    last = 0
    found = False
    for index, message in enumerate(messages):
        if _is_human(message):
            last = index
            found = True
    return last if found else 0


def _prior_turns(prior: list[Any]) -> list[list[Any]]:
    turns: list[list[Any]] = []
    index = 0
    while index < len(prior):
        if not _is_human(prior[index]):
            index += 1
            continue
        nxt = index + 1
        while nxt < len(prior) and not _is_human(prior[nxt]):
            nxt += 1
        turn = _compact_turn(prior[index], prior[index + 1 : nxt])
        if turn:
            turns.append(turn)
        index = nxt
    return turns


def _compact_turn(human: Any, rest: list[Any]) -> list[Any] | None:
    human_text = _visible_text(human)
    summary = ""
    for message in rest:
        if not _is_ai(message):
            continue
        text = _message_text(getattr(message, "content", ""))
        if text.strip():
            summary = text
    if not human_text.strip() and not summary.strip():
        return None
    turn: list[Any] = []
    if human_text.strip():
        turn.append(HumanMessage(content=human_text))
    if summary.strip():
        turn.append(AIMessage(content=_COMPACTED_SUMMARY_PREFIX + summary))
    return turn or None


def _frame_compacted_history(selected: list[Any]) -> list[Any]:
    """Tell the model that omitted tool bodies were real fetches.

    The note is attached to the first kept user message so the prepared
    request still alternates user and assistant turns. It is not written
    back to the checkpoint.
    """
    if not selected:
        return selected
    first = selected[0]
    if isinstance(first, HumanMessage) and isinstance(first.content, str):
        framed = HumanMessage(content=f"{_COMPACTED_HISTORY_NOTE}\n\n{first.content}")
        return [framed, *selected[1:]]
    return [HumanMessage(content=_COMPACTED_HISTORY_NOTE), *selected]


def _visible_text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    return _message_text(content)


def _is_human(message: Any) -> bool:
    if isinstance(message, HumanMessage):
        return True
    if isinstance(message, dict):
        return message.get("role") in {"user", "human"} or message.get("type") in {"human", "user"}
    return getattr(message, "type", None) in {"human", "user"}


def _is_ai(message: Any) -> bool:
    return isinstance(message, AIMessage) or getattr(message, "type", None) == "ai"


def _message_text(content: Any) -> str:
    """Visible text from model content, without thinking blocks or signatures.

    A string is returned unchanged. A list is the concatenation of its ``text``
    blocks, whether those blocks are dicts or objects with ``type`` and ``text``.
    When no text block exists, the result is empty, and the summary is missing.
    """
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else [content]
    parts: list[str] = []
    for block in blocks:
        text = _text_from_block(block)
        if text:
            parts.append(text)
    return "".join(parts)


def _text_from_block(block: Any) -> str | None:
    if isinstance(block, str):
        return block
    if isinstance(block, Mapping):
        block_type = block.get("type")
        text = block.get("text")
    else:
        block_type = getattr(block, "type", None)
        text = getattr(block, "text", None)
    if block_type != "text" or not isinstance(text, str):
        return None
    return text


def _final_answer(result: dict[str, Any]) -> str:
    messages = result.get("messages") or []
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.content and not message.tool_calls:
            return _message_text(message.content)
    return ""


def _write_output(
    data_dir: Path,
    *,
    thread_id: str,
    job: str,
    answer: str,
    invocation_cost: Any,
    total_spent: Any,
) -> Path:
    from poc_agent.pricing import format_usd

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    directory = data_dir / "runs" / thread_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{stamp}.md"
    body = (
        f"# Research watcher\n\n"
        f"thread_id: {thread_id}\n\n"
        f"job: {job}\n\n"
        f"invocation_cost_usd: {format_usd(invocation_cost)}\n\n"
        f"total_spent_usd: {format_usd(total_spent)}\n\n"
        f"## Answer\n\n{answer}\n"
    )
    path.write_text(body, encoding="utf-8")
    return path


__all__ = [
    "DEFAULT_JOB",
    "CostCeilingError",
    "CostGuardMiddleware",
    "MissingCredentialError",
    "RunResult",
    "SmokeResult",
    "UnknownModelError",
    "build_agent",
    "load_instructions",
    "open_checkpointer",
    "run_thread",
    "smoke_call",
]
