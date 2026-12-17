"""Stop a run before model spend can reach the POC ceiling.

The ceiling is ``POC_COST_CEILING_USD`` (default 50, and it cannot be set
above 50). Before every model call the guard prices a worst case of
``POC_MAX_INPUT_TOKENS`` input tokens at the 1-hour cache-write rate, plus
the configured output ``max_tokens`` cap (``POC_MAX_OUTPUT_TOKENS``). The
input count is one token per character and includes the system prompt and
each tool's JSON schema. Thinking-block signatures are left out of that
count. It refuses the call when current spend, or current spend plus that
worst case, is at or above 90 percent of the ceiling. At or above 75 percent
it warns and still allows the call, unless the worst case would cross the
stop line. After a call is recorded, spend at or over the stop line aborts
the run. A dollar-spend stop is a ``COST ALERT``. An input-size stop is an
``INPUT CAP ALERT``.

A per-run cap (``POC_RUN_COST_CAP_USD``, default 2) applies the same
estimate check to spend recorded during the current invocation only.
Earlier invocations of the same thread count toward the ceiling, not the cap.

Alerts are printed to stderr and written as JSON under ``data/alerts/`` so
an operator can relay them. The same row is stored in the local ledger.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from poc_agent.config import Settings
from poc_agent.ledger import Ledger
from poc_agent.pricing import (
    TokenUsage,
    UnknownModelError,
    cost_usd,
    format_usd,
    lookup_rates,
    worst_case_call_usd,
)
from poc_agent.tracing import attach_call_cost


def approximate_text_tokens(text: str) -> int:
    """Count one token per character.

    This is a ceiling, not a tokenizer: a real Claude prompt is shorter, so
    an over-cap request is refused before the provider can bill it.
    """
    return len(text)


def _json_text(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _message_text(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    return _json_text(_without_thinking_signatures(content))


def _without_thinking_signatures(content: Any) -> Any:
    """Drop thinking-block signatures before the character cap is applied.

    Haiku 5.5 returns an opaque ``signature`` on each thinking block and
    requires that block, unmodified, on the next tool result. The signature
    is an authenticator, not summary text. Counting it as one token per
    character tripped the input cap on a multi-tick run whose real spend was
    a few cents. Thinking text is still counted. The current turn still sends
    the signature; this only changes the estimate.
    """
    if isinstance(content, list):
        return [_without_thinking_signatures(item) for item in content]
    mapping = _block_mapping(content)
    if mapping is None:
        return content
    if mapping.get("type") not in {"thinking", "redacted_thinking"}:
        return content
    return {key: value for key, value in mapping.items() if key != "signature"}


def _block_mapping(content: Any) -> dict[str, Any] | None:
    if isinstance(content, dict):
        return content
    block_type = getattr(content, "type", None)
    if not isinstance(block_type, str):
        return None
    mapped: dict[str, Any] = {"type": block_type}
    for key in ("thinking", "text", "signature", "data"):
        if hasattr(content, key):
            mapped[key] = getattr(content, key)
    return mapped


def tool_schema_text(tool: Any) -> str:
    """Serialize a tool's name, description, and full JSON parameter schema."""
    if isinstance(tool, dict):
        return _json_text(tool)
    schema = None
    getter = getattr(tool, "get_input_schema", None)
    if callable(getter):
        model = getter()
        if isinstance(model, dict):
            schema = model
        elif hasattr(model, "model_json_schema"):
            schema = model.model_json_schema()
    return _json_text(
        {
            "name": getattr(tool, "name", None),
            "description": getattr(tool, "description", None),
            "parameters": schema,
        }
    )


def approximate_request_tokens(request: Any) -> int:
    """Count input characters, including the system prompt and each tool's JSON schema.

    Thinking-block signatures are omitted. See ``_without_thinking_signatures``.
    """
    parts: list[str] = []
    system = getattr(request, "system_message", None)
    if system is not None:
        parts.append(_message_text(system))
    for message in getattr(request, "messages", None) or []:
        parts.append(_message_text(message))
    for tool in getattr(request, "tools", None) or []:
        parts.append(tool_schema_text(tool))
    return approximate_text_tokens("\n".join(parts))


def prepared_request_tokens(overhead_tokens: int, messages: list[Any]) -> int:
    """Estimate a request whose system prompt and tools already cost ``overhead_tokens``."""
    message_tokens = approximate_request_tokens(
        SimpleNamespace(system_message=None, messages=messages, tools=None)
    )
    if overhead_tokens and message_tokens:
        return overhead_tokens + 1 + message_tokens
    return overhead_tokens + message_tokens


class CostCeilingError(RuntimeError):
    """The next model call could cross a stop threshold. The process should exit non-zero."""

    def __init__(self, message: str, *, alert_path: Path) -> None:
        super().__init__(message)
        self.alert_path = alert_path


@dataclass(frozen=True)
class RecordedCall:
    """A model call after it has been priced and stored."""

    cost_usd: Decimal
    estimated: bool
    model: str
    langsmith_run_id: str | None


class CostGuard:
    """Ceiling, warning line, and per-run cap for one invocation."""

    def __init__(
        self,
        *,
        settings: Settings,
        ledger: Ledger,
        thread_id: str,
        invocation_id: str,
    ) -> None:
        self.settings = settings
        self.ledger = ledger
        self.thread_id = thread_id
        self.invocation_id = invocation_id
        self.run_spent = Decimal(0)
        self._warned = False
        self.langsmith_root_run_id: str | None = None
        self.langsmith_child_run_ids: list[str] = []

    @property
    def ceiling(self) -> Decimal:
        return self.settings.cost_ceiling_usd

    @property
    def stop_at(self) -> Decimal:
        return self.ceiling * self.settings.stop_ratio

    @property
    def warn_at(self) -> Decimal:
        return self.ceiling * self.settings.warn_ratio

    def check_before_model_call(self, model_id: str) -> None:
        """Refuse the next call when it could cross the stop line or the run cap.

        Raises:
            CostCeilingError: Spend is already at the stop line, or this call's
                estimate would reach it, or the estimate would reach the per-run cap.
            UnknownModelError: ``model_id`` is not in the price table.
        """
        lookup_rates(model_id)
        estimate = self.worst_case_usd(model_id)
        spent = self.ledger.total_usd()
        projected = spent + estimate
        run_projected = self.run_spent + estimate
        if spent >= self.stop_at or projected >= self.stop_at:
            reason = (
                f"The next model call's worst-case cost is {format_usd(estimate)} USD "
                "and could cross the stop threshold. The run was stopped before that call."
            )
            self._alert("stop", spent=spent, estimate=estimate, reason=reason)
        if run_projected >= self.settings.run_cost_cap_usd:
            reason = (
                f"This run's cap is {format_usd(self.settings.run_cost_cap_usd)} USD. "
                f"The next model call's worst-case cost is {format_usd(estimate)} USD and could "
                "cross the cap. The run was stopped before that call."
            )
            self._alert("stop", spent=spent, estimate=estimate, reason=reason)
        if spent >= self.warn_at and not self._warned:
            reason = "Spend has reached the warning threshold. The call is still allowed."
            self._alert("warn", spent=spent, estimate=estimate, reason=reason)
            self._warned = True

    def worst_case_usd(self, model_id: str) -> Decimal:
        """Worst-case USD for one call at the configured input and output caps."""
        return worst_case_call_usd(
            model_id,
            max_input_tokens=self.settings.max_input_tokens,
            max_output_tokens=self.settings.max_output_tokens,
        )

    def enforce_input_cap(self, token_count: int) -> None:
        """Refuse a request whose approximated input is over ``POC_MAX_INPUT_TOKENS``."""
        cap = self.settings.max_input_tokens
        if token_count > cap:
            spent = self.ledger.total_usd()
            reason = (
                f"The request is about {token_count} input tokens, over the "
                f"POC_MAX_INPUT_TOKENS cap of {cap}. The run was stopped before that call."
            )
            self._alert(
                "stop",
                spent=spent,
                estimate=self.worst_case_usd(self._priced_model()),
                reason=reason,
                kind="input_cap",
            )

    def _priced_model(self) -> str:
        return self.settings.anthropic_model

    def record_model_call(
        self,
        *,
        configured_model: str,
        response_model: str | None,
        usage: TokenUsage | None,
    ) -> RecordedCall:
        """Price a finished call, store it, and attach the cost to LangSmith when tracing is on."""
        estimated = usage is None
        priced_model = response_model or configured_model
        if usage is None:
            usage = TokenUsage(
                input_tokens=0,
                output_tokens=0,
            )
            # Missing usage would otherwise record $0. Bill the pre-call estimate
            # so the ledger cannot fall behind a call the provider may have charged.
            amount = self.worst_case_usd(configured_model)
            priced_model = configured_model
        else:
            try:
                lookup_rates(priced_model)
            except UnknownModelError:
                priced_model = configured_model
                estimated = True
            amount = cost_usd(priced_model, usage)
        attached = attach_call_cost(cost=amount, model_id=priced_model)
        run_id = None
        if attached is not None:
            run_id = attached.run_id
            self.langsmith_child_run_ids.append(attached.run_id)
            self.langsmith_root_run_id = attached.root_run_id
        self.ledger.record_call(
            thread_id=self.thread_id,
            invocation_id=self.invocation_id,
            model=priced_model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_5m_tokens=usage.cache_write_5m_tokens,
            cache_write_1h_tokens=usage.cache_write_1h_tokens,
            cache_write_other_tokens=usage.cache_write_other_tokens,
            cost_usd=amount,
            estimated=estimated,
            langsmith_run_id=run_id,
        )
        self.run_spent += amount
        spent = self.ledger.total_usd()
        if spent >= self.stop_at:
            self._alert(
                "stop",
                spent=spent,
                estimate=amount,
                reason=(
                    "A model call was recorded and spend is now at or over the stop line. "
                    "The run was aborted."
                ),
            )
        return RecordedCall(
            cost_usd=amount,
            estimated=estimated,
            model=priced_model,
            langsmith_run_id=run_id,
        )

    def _alert(
        self,
        level: str,
        *,
        spent: Decimal,
        estimate: Decimal,
        reason: str,
        kind: str = "budget",
    ) -> None:
        if kind == "input_cap":
            label = "INPUT CAP ALERT"
            message = (
                f"{label} ({level}): spent {format_usd(spent)} USD of "
                f"{format_usd(self.ceiling)} USD ceiling "
                f"(warn at {format_usd(self.warn_at)}, stop at {format_usd(self.stop_at)}). "
                "This is the input-size cap, not the dollar-spend ceiling. "
                f"{reason}"
            )
        else:
            label = "COST ALERT"
            message = (
                f"{label} ({level}): spent {format_usd(spent)} USD of "
                f"{format_usd(self.ceiling)} USD ceiling "
                f"(warn at {format_usd(self.warn_at)}, stop at {format_usd(self.stop_at)}). "
                f"{reason}"
            )
        path = _write_alert_file(
            self.settings.data_dir,
            level=level,
            kind=kind,
            message=message,
            spent=spent,
            ceiling=self.ceiling,
            stop_at=self.stop_at,
            warn_at=self.warn_at,
            estimate=estimate,
            thread_id=self.thread_id,
        )
        self.ledger.record_alert(
            level=level,
            spent_usd=spent,
            ceiling_usd=self.ceiling,
            message=message,
            thread_id=self.thread_id,
            path=str(path),
        )
        print(message, file=sys.stderr)
        print(f"{label} file: {path}", file=sys.stderr)
        if level == "stop":
            raise CostCeilingError(message, alert_path=path)


def _write_alert_file(
    data_dir: Path,
    *,
    level: str,
    kind: str,
    message: str,
    spent: Decimal,
    ceiling: Decimal,
    stop_at: Decimal,
    warn_at: Decimal,
    estimate: Decimal,
    thread_id: str,
) -> Path:
    alerts = data_dir / "alerts"
    alerts.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    payload = {
        "level": level,
        "kind": kind,
        "created_at": datetime.now(UTC).isoformat(),
        "spent_usd": format_usd(spent),
        "ceiling_usd": format_usd(ceiling),
        "warn_usd": format_usd(warn_at),
        "stop_usd": format_usd(stop_at),
        "estimate_usd": format_usd(estimate),
        "thread_id": thread_id,
        "message": message,
    }
    text = json.dumps(payload, indent=2) + "\n"
    suffix = "input-cap" if kind == "input_cap" else level
    path = alerts / f"{stamp}-{suffix}.json"
    path.write_text(text, encoding="utf-8")
    (alerts / "latest.json").write_text(text, encoding="utf-8")
    return path


def cost_report(settings: Settings, ledger: Ledger) -> str:
    """Text report of spend versus the ceiling, for ``poc-agent cost``.

    ``latest_reconciliation`` is the ledger status. ``pending`` means LangSmith
    has not priced the run yet.
    """
    spent = ledger.total_usd()
    ceiling = settings.cost_ceiling_usd
    stop_at = ceiling * settings.stop_ratio
    warn_at = ceiling * settings.warn_ratio
    remaining = ceiling - spent
    if spent >= stop_at:
        status = "stop"
    elif spent >= warn_at:
        status = "warn"
    else:
        status = "ok"
    alert = ledger.latest_alert()
    reconciliation = ledger.latest_reconciliation()
    lines = [
        f"spent_usd={format_usd(spent)}",
        f"ceiling_usd={format_usd(ceiling)}",
        f"remaining_usd={format_usd(remaining)}",
        f"warn_usd={format_usd(warn_at)}",
        f"stop_usd={format_usd(stop_at)}",
        f"run_cap_usd={format_usd(settings.run_cost_cap_usd)}",
        f"calls={ledger.call_count()}",
        f"status={status}",
        f"latest_alert={alert.path if alert else 'none'}",
        f"latest_reconciliation={reconciliation.status if reconciliation else 'none'}",
    ]
    return "\n".join(lines) + "\n"
