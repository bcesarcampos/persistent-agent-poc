"""LangSmith tracing is configured only by environment variables.

``LANGSMITH_TRACING=true`` turns tracing on. Any other value, including an
empty string, leaves it off. ``LANGSMITH_API_KEY`` and ``LANGSMITH_PROJECT``
are read by the LangSmith client itself; this module does not set them.

When tracing is on, each priced model call adds ``poc_cost_usd`` metadata to
the current run. After the invocation, the ledger cost is read back from that
run when the API is reachable. Tracing off skips both steps and does not
construct a client.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from poc_agent.pricing import format_usd, quantize_usd


def tracing_enabled() -> bool:
    """Return whether LangSmith will export runs.

    LangSmith enables tracing only when ``LANGSMITH_TRACING`` (or the older
    ``LANGCHAIN_TRACING_V2``) is exactly ``true``.
    """
    if os.environ.get("LANGSMITH_TRACING") == "true":
        return True
    return os.environ.get("LANGCHAIN_TRACING_V2") == "true"


def attach_call_cost(*, cost: Decimal, model_id: str) -> str | None:
    """Add this call's cost to the open LangSmith run. Return the run id, or None.

    Failures are ignored. A tracing problem must not hide a local ledger write
    or turn into a model retry.
    """
    if not tracing_enabled():
        return None
    try:
        from langsmith.run_helpers import get_current_run_tree

        run = get_current_run_tree()
        if run is None:
            return None
        run.add_metadata(
            {
                "poc_cost_usd": format_usd(cost),
                "poc_cost_model": model_id,
                "poc_cost_source": "local_price_table",
            }
        )
    except Exception:  # noqa: BLE001 - tracing must not fail the agent or hide the ledger write
        return None
    run_id = getattr(run, "id", None)
    if run_id is None:
        return None
    return str(run_id)


@dataclass(frozen=True)
class Reconciliation:
    """Result of comparing the local invocation cost with a LangSmith run."""

    status: str
    local_cost_usd: Decimal
    langsmith_cost_usd: Decimal | None
    detail: str


def reconcile_invocation(
    *,
    run_id: str | None,
    local_cost: Decimal,
    read_remote_cost: Callable[[str], Decimal | None] | None = None,
) -> Reconciliation:
    """Compare ``local_cost`` with the LangSmith run when tracing is on.

    ``read_remote_cost`` overrides the client for tests. It receives the run id
    and returns LangSmith's ``total_cost``, or None when LangSmith has not
    priced the run. The local ledger stays the source of truth for the guard.
    """
    local_cost = quantize_usd(local_cost)
    if not tracing_enabled() or not run_id:
        return Reconciliation(
            status="tracing_off",
            local_cost_usd=local_cost,
            langsmith_cost_usd=None,
            detail="tracing disabled or no run id",
        )
    if not os.environ.get("LANGSMITH_API_KEY"):
        return Reconciliation(
            status="unavailable",
            local_cost_usd=local_cost,
            langsmith_cost_usd=None,
            detail="LANGSMITH_API_KEY is unset",
        )
    try:
        remote = _remote_cost(run_id) if read_remote_cost is None else read_remote_cost(run_id)
    except Exception as exc:  # noqa: BLE001 - LangSmith being down is recorded, not fatal
        return Reconciliation(
            status="unavailable",
            local_cost_usd=local_cost,
            langsmith_cost_usd=None,
            detail=type(exc).__name__,
        )
    if remote is None:
        return Reconciliation(
            status="attached",
            local_cost_usd=local_cost,
            langsmith_cost_usd=None,
            detail="metadata attached; LangSmith total_cost was empty",
        )
    remote = quantize_usd(remote)
    if remote == local_cost:
        status = "reconciled"
        detail = "LangSmith total_cost matches the local ledger"
    else:
        status = "mismatch"
        detail = f"LangSmith total_cost {format_usd(remote)} != local {format_usd(local_cost)}"
    return Reconciliation(
        status=status,
        local_cost_usd=local_cost,
        langsmith_cost_usd=remote,
        detail=detail,
    )


def _remote_cost(run_id: str) -> Decimal | None:
    from langsmith import Client

    client = Client()
    client.flush()
    run: Any = client.read_run(run_id)
    total = getattr(run, "total_cost", None)
    if total is None:
        return None
    return Decimal(str(total))
