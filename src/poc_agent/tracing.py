"""LangSmith tracing is configured only by environment variables.

``LANGSMITH_TRACING=true`` turns tracing on. Any other value, including an
empty string, leaves it off. ``LANGSMITH_API_KEY`` and ``LANGSMITH_PROJECT``
are read by the LangSmith client itself; this module does not set them.

When tracing is on, each priced model call adds ``poc_cost_usd`` metadata to
the current run. After the invocation, the ledger cost is read back from that
run when the API is reachable. Tracing off skips both steps and does not
construct a client.

LangSmith often still reports ``total_cost`` as 0 right after the run ends.
While the local cost is above 0 and the remote cost is 0 or missing, the
comparison waits with backoff up to ``POC_RECONCILE_MAX_WAIT_SECONDS``
(default 30). If the cost is still not ready, the status is ``pending``.
``mismatch`` is a non-zero remote total that differs by more than 0.000001 USD.
The run is loaded with ``Client.runs.retrieve``.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from poc_agent.pricing import format_usd, quantize_usd

DEFAULT_RECONCILE_MAX_WAIT_SECONDS = 30.0
RECONCILE_TOLERANCE_USD = Decimal("0.000001")
_BACKOFF_STEPS = (1.0, 2.0, 4.0, 8.0)


@dataclass(frozen=True)
class AttachedRun:
    """The LangSmith run that received this call's cost, and its trace root."""

    run_id: str
    root_run_id: str


def tracing_enabled() -> bool:
    """Return whether LangSmith will export runs.

    LangSmith enables tracing only when ``LANGSMITH_TRACING`` (or the older
    ``LANGCHAIN_TRACING_V2``) is exactly ``true``.
    """
    if os.environ.get("LANGSMITH_TRACING") == "true":
        return True
    return os.environ.get("LANGCHAIN_TRACING_V2") == "true"


def attach_call_cost(*, cost: Decimal, model_id: str) -> AttachedRun | None:
    """Add this call's cost onto the open run and accumulate it on the trace root.

    ``poc_cost_usd`` is the sum of calls attached to that run, not the latest
    call alone. Failures are ignored so a tracing problem cannot hide a ledger
    write or turn into a model retry.
    """
    if not tracing_enabled():
        return None
    try:
        from langsmith.run_helpers import get_current_run_tree

        run = get_current_run_tree()
        if run is None:
            return None
        _accumulate_cost(run, cost, model_id)
        root = _root_run(run)
        if root is not run:
            _accumulate_cost(root, cost, model_id)
    except Exception:  # noqa: BLE001 - tracing must not fail the agent or hide the ledger write
        return None
    run_id = getattr(run, "id", None)
    root_id = getattr(root, "id", None)
    if run_id is None or root_id is None:
        return None
    return AttachedRun(run_id=str(run_id), root_run_id=str(root_id))


@dataclass(frozen=True)
class Reconciliation:
    """Result of comparing the local invocation cost with a LangSmith run."""

    status: str
    local_cost_usd: Decimal
    langsmith_cost_usd: Decimal | None
    detail: str


def reconcile_invocation(
    *,
    root_run_id: str | None,
    local_cost: Decimal,
    child_run_ids: list[str] | None = None,
    read_remote_cost: Callable[[str], Decimal | None] | None = None,
    sleep: Callable[[float], None] | None = None,
    max_wait_seconds: float | None = None,
) -> Reconciliation:
    """Compare ``local_cost`` with the trace root, or with the sum of child runs.

    ``read_remote_cost`` overrides the client for tests. It receives a run id
    and returns LangSmith's ``total_cost``, or None when that run has no cost.
    The root total is used when it is present. Otherwise the distinct child
    LLM runs are summed. A single child id is never treated as the invocation.
    The local ledger stays the source of truth for the guard.

    When the local cost is above zero and LangSmith still reports 0 or None,
    the read is repeated. ``sleep`` replaces ``time.sleep`` in tests. The wait
    is capped by ``max_wait_seconds`` or ``POC_RECONCILE_MAX_WAIT_SECONDS``.
    """
    local_cost = quantize_usd(local_cost)
    if not tracing_enabled() or not root_run_id:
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
    sleeper = time.sleep if sleep is None else sleep
    delays = _backoff_delays(_max_wait_seconds(max_wait_seconds))
    remote: Decimal | None = None
    try:
        for attempt in range(len(delays) + 1):
            remote = _reconciled_remote(
                root_run_id,
                child_run_ids or [],
                read_remote_cost,
            )
            if remote is not None:
                remote = quantize_usd(remote)
            if not _cost_not_ready(remote, local_cost):
                break
            if attempt >= len(delays):
                break
            sleeper(delays[attempt])
    except Exception as exc:  # noqa: BLE001 - LangSmith being down is recorded, not fatal
        return Reconciliation(
            status="unavailable",
            local_cost_usd=local_cost,
            langsmith_cost_usd=None,
            detail=type(exc).__name__,
        )
    return _reconciliation_from_costs(local_cost, remote)


def _cost_not_ready(remote: Decimal | None, local_cost: Decimal) -> bool:
    """True when LangSmith has not priced a run that the ledger already charged."""
    if local_cost <= 0:
        return False
    return remote is None or remote == 0


def _reconciliation_from_costs(local_cost: Decimal, remote: Decimal | None) -> Reconciliation:
    if _cost_not_ready(remote, local_cost):
        observed = "empty" if remote is None else format_usd(remote)
        return Reconciliation(
            status="pending",
            local_cost_usd=local_cost,
            langsmith_cost_usd=remote,
            detail=(
                f"LangSmith total_cost {observed} is not ready; local {format_usd(local_cost)}"
            ),
        )
    if remote is None:
        return Reconciliation(
            status="attached",
            local_cost_usd=local_cost,
            langsmith_cost_usd=None,
            detail="metadata attached; LangSmith total_cost was empty",
        )
    if abs(remote - local_cost) <= RECONCILE_TOLERANCE_USD:
        return Reconciliation(
            status="reconciled",
            local_cost_usd=local_cost,
            langsmith_cost_usd=remote,
            detail="LangSmith total_cost matches the local ledger",
        )
    return Reconciliation(
        status="mismatch",
        local_cost_usd=local_cost,
        langsmith_cost_usd=remote,
        detail=f"LangSmith total_cost {format_usd(remote)} != local {format_usd(local_cost)}",
    )


def _max_wait_seconds(explicit: float | None) -> float:
    if explicit is not None:
        return max(0.0, float(explicit))
    raw = os.environ.get("POC_RECONCILE_MAX_WAIT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_RECONCILE_MAX_WAIT_SECONDS
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_RECONCILE_MAX_WAIT_SECONDS


def _backoff_delays(max_wait_seconds: float) -> list[float]:
    remaining = max_wait_seconds
    delays: list[float] = []
    for step in _BACKOFF_STEPS:
        if remaining <= 0:
            break
        take = min(step, remaining)
        delays.append(take)
        remaining -= take
    if remaining > 0:
        delays.append(remaining)
    return delays


def _stored_metadata(run: Any) -> dict[str, Any]:
    extra = getattr(run, "extra", None)
    if isinstance(extra, dict):
        metadata = extra.get("metadata")
        if isinstance(metadata, dict):
            return metadata
    metadata = getattr(run, "metadata", None)
    if isinstance(metadata, dict):
        return metadata
    return {}


def _accumulate_cost(run: Any, cost: Decimal, model_id: str) -> None:
    current = _stored_metadata(run).get("poc_cost_usd")
    try:
        previous = Decimal(str(current)) if current not in (None, "") else Decimal(0)
    except Exception:  # noqa: BLE001 - a bad metadata value must not drop the new cost
        previous = Decimal(0)
    run.add_metadata(
        {
            "poc_cost_usd": format_usd(previous + cost),
            "poc_cost_model": model_id,
            "poc_cost_source": "local_price_table",
        }
    )


def _root_run(run: Any) -> Any:
    seen: set[int] = set()
    current = run
    while True:
        parent = getattr(current, "parent_run", None)
        if parent is None or id(parent) in seen:
            return current
        seen.add(id(current))
        current = parent


def _read_remote(
    run_id: str,
    read_remote_cost: Callable[[str], Decimal | None] | None,
) -> Decimal | None:
    if read_remote_cost is not None:
        return read_remote_cost(run_id)
    return _remote_cost(run_id)


def _reconciled_remote(
    root_run_id: str,
    child_run_ids: list[str],
    read_remote_cost: Callable[[str], Decimal | None] | None,
) -> Decimal | None:
    root_cost = _read_remote(root_run_id, read_remote_cost)
    if root_cost is not None:
        return root_cost
    children = [run_id for run_id in dict.fromkeys(child_run_ids) if run_id != root_run_id]
    if not children:
        return None
    parts: list[Decimal] = []
    for run_id in children:
        part = _read_remote(run_id, read_remote_cost)
        if part is None:
            return None
        parts.append(part)
    return sum(parts, Decimal(0))


def _remote_cost(run_id: str) -> Decimal | None:
    import asyncio

    from langsmith import Client
    from langsmith import utils as ls_utils

    client = Client()
    client.flush()
    project_name = ls_utils.get_tracer_project() or "default"
    project_id = str(client.read_project(project_name=project_name).id)

    async def _retrieve() -> Any:
        # Sync callers use one asyncio.run, as Client.runs.retrieve is async.
        # selects must name every field this function reads.
        return await client.runs.retrieve(
            run_id,
            project_id=project_id,
            selects=["ID", "TOTAL_COST"],
        )

    run = asyncio.run(_retrieve())
    total = getattr(run, "total_cost", None)
    if total is None:
        return None
    return Decimal(str(total))
