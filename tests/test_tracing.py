"""LangSmith attach and reconcile. Tracing off is the default and never builds a client."""

from __future__ import annotations

import warnings
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from poc_agent.tracing import attach_call_cost, reconcile_invocation, tracing_enabled


class _Run:
    def __init__(self, run_id: str, parent: _Run | None = None) -> None:
        self.id = run_id
        self.parent_run = parent
        self.extra: dict[str, dict[str, str]] = {"metadata": {}}

    def add_metadata(self, metadata: dict[str, str]) -> None:
        self.extra["metadata"].update(metadata)


def test_tracing_off_skips_attach_and_reconcile(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    assert tracing_enabled() is False
    assert attach_call_cost(cost=Decimal(1), model_id="claude-haiku-5-5") is None
    result = reconcile_invocation(root_run_id="root", local_cost=Decimal(1))
    assert result.status == "tracing_off"


def test_attach_accumulates_cost_on_the_run_and_the_root(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    root = _Run("root")
    first = _Run("child-1", parent=root)
    second = _Run("child-2", parent=root)
    pending = iter((first, second))
    monkeypatch.setattr("langsmith.run_helpers.get_current_run_tree", lambda: next(pending))

    attached_first = attach_call_cost(cost=Decimal("0.10"), model_id="claude-haiku-5-5")
    attached_second = attach_call_cost(cost=Decimal("0.25"), model_id="claude-haiku-5-5")

    assert attached_first is not None
    assert attached_first.run_id == "child-1"
    assert attached_first.root_run_id == "root"
    assert attached_second is not None
    assert attached_second.run_id == "child-2"
    assert first.extra["metadata"]["poc_cost_usd"] == "0.10000000"
    assert second.extra["metadata"]["poc_cost_usd"] == "0.25000000"
    assert root.extra["metadata"]["poc_cost_usd"] == "0.35000000"
    assert root.extra["metadata"]["poc_cost_source"] == "local_price_table"


def test_reconcile_uses_the_root_total_for_several_calls(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    remote = {
        "root": Decimal("0.35"),
        "child-1": Decimal("0.10"),
        "child-2": Decimal("0.25"),
    }

    def read_remote(run_id: str) -> Decimal:
        return remote[run_id]

    result = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        child_run_ids=["child-1", "child-2"],
        read_remote_cost=read_remote,
    )
    assert result.status == "reconciled"
    assert result.langsmith_cost_usd == Decimal("0.35000000")


def test_reconcile_sums_child_runs_when_the_root_has_no_cost(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")

    def read_remote(run_id: str) -> Decimal | None:
        if run_id == "root":
            return None
        return {"child-1": Decimal("0.10"), "child-2": Decimal("0.25")}[run_id]

    result = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        child_run_ids=["child-1", "child-2"],
        read_remote_cost=read_remote,
    )
    assert result.status == "reconciled"


def test_reconcile_reports_a_mismatch_against_the_root(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")

    def read_remote(run_id: str) -> Decimal:
        assert run_id == "root"
        return Decimal("0.25")

    result = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        child_run_ids=["child-1", "child-2"],
        read_remote_cost=read_remote,
    )
    assert result.status == "mismatch"
    assert result.langsmith_cost_usd == Decimal("0.25000000")


def test_reconcile_without_a_key_does_not_need_a_client(monkeypatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    result = reconcile_invocation(root_run_id="root", local_cost=Decimal(1), child_run_ids=["child-1"])
    assert result.status == "unavailable"


def _enable_tracing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    monkeypatch.delenv("POC_RECONCILE_MAX_WAIT_SECONDS", raising=False)


def test_reconcile_retries_a_pending_cost_until_it_matches(monkeypatch) -> None:
    _enable_tracing(monkeypatch)
    seen = {"n": 0}
    slept: list[float] = []

    def read_remote(run_id: str) -> Decimal | None:
        assert run_id == "root"
        seen["n"] += 1
        if seen["n"] == 1:
            return None
        if seen["n"] == 2:
            return Decimal(0)
        return Decimal("0.35")

    result = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        read_remote_cost=read_remote,
        sleep=slept.append,
        max_wait_seconds=30,
    )
    assert result.status == "reconciled"
    assert result.langsmith_cost_usd == Decimal("0.35000000")
    assert seen["n"] == 3
    assert slept == [1.0, 2.0]
    assert sum(slept) < 30


def test_reconcile_stays_pending_when_langsmith_cost_stays_zero(monkeypatch) -> None:
    _enable_tracing(monkeypatch)
    slept: list[float] = []

    def read_remote(run_id: str) -> Decimal:
        assert run_id == "root"
        return Decimal(0)

    result = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        read_remote_cost=read_remote,
        sleep=slept.append,
        max_wait_seconds=30,
    )
    assert result.status == "pending"
    assert result.langsmith_cost_usd == Decimal(0)
    assert "mismatch" not in result.detail
    assert "!=" not in result.detail
    assert sum(slept) == 30

    slept.clear()
    monkeypatch.setenv("POC_RECONCILE_MAX_WAIT_SECONDS", "3")
    configured = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        read_remote_cost=read_remote,
        sleep=slept.append,
    )
    assert configured.status == "pending"
    assert sum(slept) == 3


def test_reconcile_mismatch_requires_a_real_nonzero_difference(monkeypatch) -> None:
    _enable_tracing(monkeypatch)
    slept: list[float] = []

    def read_remote(run_id: str) -> Decimal:
        assert run_id == "root"
        return Decimal("0.25")

    result = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        read_remote_cost=read_remote,
        sleep=slept.append,
        max_wait_seconds=30,
    )
    assert result.status == "mismatch"
    assert result.langsmith_cost_usd == Decimal("0.25000000")
    assert slept == []

    close = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        read_remote_cost=lambda _run_id: Decimal("0.3500005"),
        sleep=slept.append,
    )
    assert close.status == "reconciled"
    assert slept == []

    apart = reconcile_invocation(
        root_run_id="root",
        local_cost=Decimal("0.35"),
        read_remote_cost=lambda _run_id: Decimal("0.350002"),
        sleep=slept.append,
    )
    assert apart.status == "mismatch"
    assert slept == []


def test_remote_cost_uses_runs_retrieve(monkeypatch) -> None:
    from poc_agent.tracing import _remote_cost

    calls: dict[str, object] = {}

    class _Runs:
        async def retrieve(
            self,
            run_id: str,
            *,
            project_id: str,
            selects: list[str],
        ) -> SimpleNamespace:
            calls["retrieve"] = {
                "run_id": run_id,
                "project_id": project_id,
                "selects": list(selects),
            }
            return SimpleNamespace(total_cost=0.125)

    class _Client:
        def __init__(self) -> None:
            self.runs = _Runs()

        def flush(self) -> None:
            calls["flushed"] = True

        def read_project(self, *, project_name: str) -> SimpleNamespace:
            calls["project_name"] = project_name
            return SimpleNamespace(id="proj-1")

        def read_run(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("read_run is deprecated")

    monkeypatch.setattr("langsmith.Client", _Client)
    source = Path(__file__).resolve().parents[1].joinpath("src/poc_agent/tracing.py").read_text(
        encoding="utf-8"
    )
    assert ".read_run(" not in source
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        cost = _remote_cost("run-1")
    assert cost == Decimal("0.125")
    assert calls["flushed"] is True
    assert calls["project_name"]
    assert calls["retrieve"] == {
        "run_id": "run-1",
        "project_id": "proj-1",
        "selects": ["ID", "TOTAL_COST"],
    }
