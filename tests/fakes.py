"""In-process stand-ins. These tests must not call a model API or open a socket."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from poc_agent.config import Settings
from poc_agent.pricing import MAX_OUTPUT_TOKENS


def make_settings(data_dir: Path, **overrides: object) -> Settings:
    """Settings that point at a temporary directory and a priced model."""
    values: dict[str, object] = {
        "anthropic_api_key": "",
        "anthropic_model": "claude-haiku-5-5",
        "langsmith_api_key": "",
        "langsmith_tracing": False,
        "langsmith_project": "",
        "cost_ceiling_usd": Decimal(50),
        "run_cost_cap_usd": Decimal(2),
        "warn_ratio": Decimal("0.75"),
        "stop_ratio": Decimal("0.90"),
        "max_input_tokens": 100_000,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "data_dir": data_dir,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class ScriptedChatModel(BaseChatModel):
    """Returns a fixed sequence of messages and records every call and tool list."""

    responses: list[AIMessage]
    calls: list[list[object]] = Field(default_factory=list)
    seen_tools: list[list[str]] = Field(default_factory=list)
    index: int = 0
    model_name: str = "claude-haiku-5-5"

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _get_ls_params(self, **kwargs: object) -> dict[str, str]:
        return {"ls_provider": "anthropic", "ls_model_name": self.model_name}

    def bind_tools(self, tools: object, **kwargs: object) -> ScriptedChatModel:
        names: list[str] = []
        for item in tools:  # type: ignore[union-attr]
            name = getattr(item, "name", None)
            if name is None and isinstance(item, dict):
                name = item.get("name")
            if isinstance(name, str):
                names.append(name)
        self.seen_tools.append(names)
        return self

    def _generate(
        self,
        messages: list[object],
        stop: object = None,
        run_manager: object = None,
        **kwargs: object,
    ) -> ChatResult:
        self.calls.append(list(messages))
        if self.index >= len(self.responses):
            msg = "scripted model was called more times than it has responses"
            raise RuntimeError(msg)
        message = self.responses[self.index]
        self.index += 1
        return ChatResult(generations=[ChatGeneration(message=message)])


def usage(input_tokens: int = 100, output_tokens: int = 20) -> dict[str, int]:
    """Usage metadata large enough to be a non-zero Haiku charge."""
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
