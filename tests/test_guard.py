"""Ledger totals and the ceiling guard. No model and no network."""

from __future__ import annotations

from decimal import Decimal

import pytest

from poc_agent.guard import (
    CostCeilingError,
    CostGuard,
    approximate_request_tokens,
    approximate_text_tokens,
    cost_report,
    tool_schema_text,
)
from poc_agent.ledger import Ledger
from poc_agent.pricing import MAX_OUTPUT_TOKENS, TokenUsage, format_usd, worst_case_call_usd
from tests.fakes import make_settings


def _seed(ledger: Ledger, cost: str, *, thread_id: str = "seed") -> None:
    ledger.record_call(
        thread_id=thread_id,
        invocation_id="seed",
        model="claude-haiku-5-5",
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_write_other_tokens=0,
        cost_usd=Decimal(cost),
        estimated=False,
        langsmith_run_id=None,
    )


def _guard(tmp_path, ledger: Ledger, **overrides: object) -> CostGuard:
    settings = make_settings(tmp_path, **overrides)
    return CostGuard(
        settings=settings,
        ledger=ledger,
        thread_id="thread-1",
        invocation_id="invocation-1",
    )


def test_ledger_sums_decimal_costs(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _seed(ledger, "0.10")
    _seed(ledger, "0.20")
    assert ledger.total_usd() == Decimal("0.30")
    assert ledger.call_count() == 2


def test_record_prices_token_usage(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    guard = _guard(tmp_path, ledger)
    recorded = guard.record_model_call(
        configured_model="claude-haiku-5-5",
        response_model=None,
        usage=TokenUsage(input_tokens=10_000, output_tokens=10_000),
    )
    assert recorded.cost_usd == Decimal("0.006")
    assert recorded.estimated is False
    assert ledger.total_usd() == Decimal("0.006")
    assert guard.run_spent == Decimal("0.006")


def test_missing_usage_records_the_estimate_instead_of_zero(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    guard = _guard(tmp_path, ledger)
    recorded = guard.record_model_call(
        configured_model="claude-haiku-5-5",
        response_model=None,
        usage=None,
    )
    assert recorded.estimated is True
    assert recorded.cost_usd == worst_case_call_usd(
        "claude-haiku-5-5",
        max_input_tokens=100_000,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    assert recorded.cost_usd > 0


def test_warns_at_75_percent_and_still_allows_the_call(tmp_path, capsys) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _seed(ledger, "37.50")
    guard = _guard(tmp_path, ledger)
    guard.check_before_model_call("claude-haiku-5-5")
    guard.check_before_model_call("claude-haiku-5-5")
    alert_files = [path for path in (tmp_path / "alerts").glob("*.json") if path.name != "latest.json"]
    assert len(alert_files) == 1
    assert "warn" in alert_files[0].name
    assert "COST ALERT (warn)" in capsys.readouterr().err
    assert ledger.call_count() == 1


def test_blocks_when_spend_is_at_the_stop_line(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _seed(ledger, "45")
    guard = _guard(tmp_path, ledger)
    with pytest.raises(CostCeilingError, match="stop"):
        guard.check_before_model_call("claude-haiku-5-5")
    latest = (tmp_path / "alerts" / "latest.json").read_text(encoding="utf-8")
    assert '"level": "stop"' in latest
    assert ledger.call_count() == 1


def test_blocks_when_the_next_worst_case_would_cross_the_stop_line(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    estimate = worst_case_call_usd(
        "claude-haiku-5-5",
        max_input_tokens=100_000,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    # Just under the $45 stop line, but not by enough to fit another capped call.
    spent = Decimal(45) - (estimate / 2)
    _seed(ledger, format_usd(spent))
    guard = _guard(tmp_path, ledger)
    with pytest.raises(CostCeilingError, match="worst-case"):
        guard.check_before_model_call("claude-haiku-5-5")


def test_recorded_usage_at_the_stop_line_aborts(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _seed(ledger, "44")
    guard = _guard(tmp_path, ledger)
    with pytest.raises(CostCeilingError, match="aborted"):
        guard.record_model_call(
            configured_model="claude-haiku-5-5",
            response_model=None,
            usage=TokenUsage(input_tokens=10_000_000, output_tokens=100),
        )
    assert ledger.total_usd() >= Decimal(45)
    assert '"level": "stop"' in (tmp_path / "alerts" / "latest.json").read_text(encoding="utf-8")


def test_input_cap_refuses_before_a_call(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    guard = _guard(tmp_path, ledger)
    assert approximate_text_tokens("x" * 100_000) == 100_000
    assert approximate_text_tokens("ab") == 2
    guard.enforce_input_cap(100_000)
    with pytest.raises(CostCeilingError, match="POC_MAX_INPUT_TOKENS"):
        guard.enforce_input_cap(100_001)


def test_request_count_includes_system_prompt_and_full_tool_schema() -> None:
    from types import SimpleNamespace

    from pydantic import BaseModel, Field

    class _Schema(BaseModel):
        feed_id: str = Field(description="configured public feed id")

    class _Tool:
        name = "read_public_feed"
        description = "fetch"

        def get_input_schema(self) -> type[_Schema]:
            return _Schema

    system = SimpleNamespace(content=[{"type": "text", "text": "You are a watcher."}])
    human = SimpleNamespace(content="hi")
    tool = _Tool()
    request = SimpleNamespace(system_message=system, messages=[human], tools=[tool])
    schema = tool_schema_text(tool)
    assert "configured public feed id" in schema
    assert "feed_id" in schema
    counted = approximate_request_tokens(request)
    expected = '[{"text": "You are a watcher.", "type": "text"}]\nhi\n' + schema
    assert counted == len(expected)
    assert counted > len("You are a watcher.") + len("hi") + len(tool.name) + len(tool.description)


def test_per_run_cap_blocks_even_when_the_ceiling_has_room(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    guard = _guard(tmp_path, ledger, run_cost_cap_usd=Decimal("0.01"))
    with pytest.raises(CostCeilingError, match="cap"):
        guard.check_before_model_call("claude-haiku-5-5")
    assert '"level": "stop"' in (tmp_path / "alerts" / "latest.json").read_text(encoding="utf-8")


def test_under_the_warning_line_does_not_alert(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _seed(ledger, "1")
    guard = _guard(tmp_path, ledger)
    guard.check_before_model_call("claude-haiku-5-5")
    assert not (tmp_path / "alerts").exists()


def test_cost_report_shows_spend_versus_ceiling(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _seed(ledger, "10")
    report = cost_report(make_settings(tmp_path), ledger)
    assert "spent_usd=10.00000000" in report
    assert "ceiling_usd=50.00000000" in report
    assert "stop_usd=45.00000000" in report
    assert "warn_usd=37.50000000" in report
    assert "run_cap_usd=2.00000000" in report
    assert "status=ok" in report
    assert "calls=1" in report
