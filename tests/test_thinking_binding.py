"""A tick's thinking blocks must stay valid for every model call inside that tick.

Anthropic binds each thinking signature to everything sent before the block (system
prompt, tools, earlier messages). Compaction recomputes the prior-turn window on every
model call, so a tick whose tool bodies push the estimate over the history budget would
send a shorter prefix on call 2 than on call 1 and the API answers 400. This stand-in
model signs thinking blocks with a digest of the request prefix and rejects any block
whose prefix changed. No network.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatResult
from pydantic import Field

from poc_agent.agent import run_thread
from tests.fakes import ScriptedChatModel, make_settings, usage
from tests.test_history import _Opener, _tool


class BindingError(RuntimeError):
    """Mirrors the API's 'block is bound to a different conversation' 400."""


def _digest(messages: list[object]) -> str:
    rows = [
        (getattr(m, "type", ""), getattr(m, "content", ""), getattr(m, "tool_calls", None) or [])
        for m in messages
    ]
    return hashlib.sha256(json.dumps(rows, default=str, sort_keys=True).encode()).hexdigest()


def _thinking_blocks(message: object) -> list[dict]:
    content = getattr(message, "content", None)
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == "thinking"]


class BindingModel(ScriptedChatModel):
    bindings: dict[str, str] = Field(default_factory=dict)  # signature -> prefix digest
    counter: list[int] = Field(default_factory=lambda: [0])

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:  # type: ignore[no-untyped-def]
        for index, message in enumerate(messages):
            for block in _thinking_blocks(message):
                if self.bindings.get(block.get("signature")) != _digest(messages[:index]):
                    msg = f"400 messages.{index}.content.0: Invalid signature in thinking block"
                    raise BindingError(msg)
        result = super()._generate(messages, stop, run_manager, **kwargs)
        reply = result.generations[0].message
        for block in _thinking_blocks(reply):
            self.counter[0] += 1
            block["signature"] = f"sig-{self.counter[0]}"
            self.bindings[block["signature"]] = _digest(list(messages))
        return result


def _with_thinking(message: AIMessage, label: str) -> AIMessage:
    blocks = [{"type": "thinking", "thinking": label, "signature": "pending"}]
    if isinstance(message.content, str) and message.content:
        blocks.append({"type": "text", "text": message.content})
    return AIMessage(
        content=blocks, tool_calls=message.tool_calls, usage_metadata=usage()
    )


def _tick_responses(tick: int) -> list[AIMessage]:
    both = AIMessage(
        content="",
        tool_calls=[
            _tool("arxiv", f"a{tick}").tool_calls[0],
            _tool("hackernews", f"h{tick}").tool_calls[0],
        ],
        usage_metadata=usage(),
    )
    summary = AIMessage(content=f"SUMMARY-{tick} " + ("s" * 1_500), usage_metadata=usage())
    return [_with_thinking(both, f"plan {tick}"), _with_thinking(summary, f"write {tick}")]


@pytest.mark.parametrize("max_input_tokens", [24_000])
def test_thread_stays_valid_when_tool_bodies_cross_the_history_budget(
    tmp_path, max_input_tokens
) -> None:
    """Replay many ticks on one thread. History is trimmed between calls of the same tick."""
    settings = make_settings(
        tmp_path, anthropic_api_key="present", max_input_tokens=max_input_tokens
    )
    opener = _Opener()
    opener.arxiv = b"A" * 2_500
    opener.hn = b"H" * 2_500
    signed = 0
    for tick in range(1, 31):
        model = BindingModel(responses=_tick_responses(tick))
        run_thread(
            settings=settings,
            thread_id="daily",
            job=f"summarize tick {tick}",
            model=model,
            opener=opener,
        )
        signed += model.counter[0]
    assert signed == 60
    # The window really was trimmed, so the test exercised the budget.
    assert "SUMMARY-1 " not in json.dumps(model.calls[0], default=str)
