"""LangSmith attach and reconcile. Tracing off is the default and never builds a client."""

from __future__ import annotations

from decimal import Decimal

from poc_agent.tracing import attach_call_cost, reconcile_invocation, tracing_enabled


def test_tracing_off_skips_attach_and_reconcile(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    assert tracing_enabled() is False
    assert attach_call_cost(cost=Decimal(1), model_id="claude-haiku-5-5") is None
    result = reconcile_invocation(run_id="run-1", local_cost=Decimal(1))
    assert result.status == "tracing_off"


def test_attach_writes_cost_metadata_on_the_current_run(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    class _Run:
        id = "run-local-1"

        def add_metadata(self, metadata: dict[str, str]) -> None:
            self.metadata = metadata

    run = _Run()
    monkeypatch.setattr("langsmith.run_helpers.get_current_run_tree", lambda: run)
    assert attach_call_cost(cost=Decimal("0.125"), model_id="claude-haiku-5-5") == "run-local-1"
    assert run.metadata["poc_cost_usd"] == "0.12500000"
    assert run.metadata["poc_cost_source"] == "local_price_table"


def test_reconcile_reports_a_mismatch_without_calling_the_client(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")

    def read_remote(run_id: str) -> Decimal:
        assert run_id == "run-1"
        return Decimal(2)

    result = reconcile_invocation(
        run_id="run-1",
        local_cost=Decimal(1),
        read_remote_cost=read_remote,
    )
    assert result.status == "mismatch"
    assert result.langsmith_cost_usd == Decimal("2.00000000")


def test_reconcile_without_a_key_does_not_need_a_client(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    result = reconcile_invocation(run_id="run-1", local_cost=Decimal(1))
    assert result.status == "unavailable"
