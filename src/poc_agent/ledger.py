"""Local SQLite ledger of model-call cost, alerts, and LangSmith reconciliation.

The database lives under the POC data directory (gitignored). Amounts are
stored as decimal strings so totals are summed in ``Decimal``, not binary
float.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from poc_agent.pricing import format_usd, quantize_usd


def utc_now() -> str:
    """Current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class AlertRow:
    """One cost-guard alert stored in the ledger."""

    created_at: str
    level: str
    spent_usd: str
    ceiling_usd: str
    message: str
    thread_id: str | None
    path: str


@dataclass(frozen=True)
class ReconciliationRow:
    """One comparison between the local ledger and a LangSmith run."""

    created_at: str
    thread_id: str
    invocation_id: str
    langsmith_run_id: str | None
    local_cost_usd: str
    langsmith_cost_usd: str | None
    status: str
    detail: str


@dataclass(frozen=True)
class TriggerRow:
    """One schedule tick recorded for the reuse metric.

    ``reused`` and ``paid`` are 0 or 1. A row with no ``content_hash`` is a
    failed fetch: it is not a snapshot and it is not a reuse.
    """

    id: int
    created_at: str
    schedule_id: str
    thread_id: str
    content_hash: str | None
    reused: int
    paid: int
    output_path: str | None
    detail: str | None


class Ledger:
    """Append-only spend ledger in a single SQLite file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS calls (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    thread_id TEXT NOT NULL,
                    invocation_id TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    cache_read_tokens INTEGER NOT NULL,
                    cache_write_5m_tokens INTEGER NOT NULL,
                    cache_write_1h_tokens INTEGER NOT NULL,
                    cache_write_other_tokens INTEGER NOT NULL,
                    cost_usd TEXT NOT NULL,
                    estimated INTEGER NOT NULL,
                    langsmith_run_id TEXT
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    level TEXT NOT NULL,
                    spent_usd TEXT NOT NULL,
                    ceiling_usd TEXT NOT NULL,
                    message TEXT NOT NULL,
                    thread_id TEXT,
                    path TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reconciliations (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    thread_id TEXT NOT NULL,
                    invocation_id TEXT NOT NULL,
                    langsmith_run_id TEXT,
                    local_cost_usd TEXT NOT NULL,
                    langsmith_cost_usd TEXT,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS schedule_triggers (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    schedule_id TEXT NOT NULL,
                    thread_id TEXT NOT NULL,
                    content_hash TEXT,
                    reused INTEGER NOT NULL,
                    paid INTEGER NOT NULL,
                    output_path TEXT,
                    detail TEXT
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def record_call(
        self,
        *,
        thread_id: str,
        invocation_id: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cache_write_5m_tokens: int,
        cache_write_1h_tokens: int,
        cache_write_other_tokens: int,
        cost_usd: Decimal,
        estimated: bool,
        langsmith_run_id: str | None,
    ) -> None:
        """Append one priced model call."""
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO calls (
                    created_at, thread_id, invocation_id, model,
                    input_tokens, output_tokens, cache_read_tokens,
                    cache_write_5m_tokens, cache_write_1h_tokens,
                    cache_write_other_tokens, cost_usd, estimated, langsmith_run_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now(),
                    thread_id,
                    invocation_id,
                    model,
                    input_tokens,
                    output_tokens,
                    cache_read_tokens,
                    cache_write_5m_tokens,
                    cache_write_1h_tokens,
                    cache_write_other_tokens,
                    format_usd(cost_usd),
                    1 if estimated else 0,
                    langsmith_run_id,
                ),
            )

    def record_alert(
        self,
        *,
        level: str,
        spent_usd: Decimal,
        ceiling_usd: Decimal,
        message: str,
        thread_id: str | None,
        path: str,
    ) -> None:
        """Append an alert row pointing at the operator-facing alert file."""
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alerts (
                    created_at, level, spent_usd, ceiling_usd, message, thread_id, path
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now(),
                    level,
                    format_usd(spent_usd),
                    format_usd(ceiling_usd),
                    message,
                    thread_id,
                    path,
                ),
            )

    def record_reconciliation(
        self,
        *,
        thread_id: str,
        invocation_id: str,
        langsmith_run_id: str | None,
        local_cost_usd: Decimal,
        langsmith_cost_usd: Decimal | None,
        status: str,
        detail: str,
    ) -> None:
        """Append the result of attaching or comparing cost on a LangSmith run."""
        remote = None if langsmith_cost_usd is None else format_usd(langsmith_cost_usd)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reconciliations (
                    created_at, thread_id, invocation_id, langsmith_run_id,
                    local_cost_usd, langsmith_cost_usd, status, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now(),
                    thread_id,
                    invocation_id,
                    langsmith_run_id,
                    format_usd(local_cost_usd),
                    remote,
                    status,
                    detail,
                ),
            )

    def record_trigger(
        self,
        *,
        schedule_id: str,
        thread_id: str,
        content_hash: str | None,
        reused: int,
        paid: int,
        output_path: str | None,
        detail: str | None,
    ) -> None:
        """Append one schedule tick. This does not change ``calls`` or spend."""
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO schedule_triggers (
                    created_at, schedule_id, thread_id, content_hash,
                    reused, paid, output_path, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now(),
                    schedule_id,
                    thread_id,
                    content_hash,
                    1 if reused else 0,
                    1 if paid else 0,
                    output_path,
                    detail,
                ),
            )

    def list_triggers(self) -> list[TriggerRow]:
        """Schedule ticks in insertion order."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, schedule_id, thread_id, content_hash,
                       reused, paid, output_path, detail
                FROM schedule_triggers
                ORDER BY id ASC
                """
            ).fetchall()
        return [
            TriggerRow(
                id=int(row["id"]),
                created_at=row["created_at"],
                schedule_id=row["schedule_id"],
                thread_id=row["thread_id"],
                content_hash=row["content_hash"],
                reused=int(row["reused"]),
                paid=int(row["paid"]),
                output_path=row["output_path"],
                detail=row["detail"],
            )
            for row in rows
        ]

    def total_usd(self) -> Decimal:
        """Sum of every recorded call."""
        return self._sum("SELECT cost_usd FROM calls")

    def invocation_total_usd(self, invocation_id: str) -> Decimal:
        """Sum of calls for one CLI invocation."""
        return self._sum(
            "SELECT cost_usd FROM calls WHERE invocation_id = ?",
            (invocation_id,),
        )

    def call_count(self) -> int:
        """Number of recorded model calls."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM calls").fetchone()
        return int(row["n"])

    def invocation_spend(self) -> list[tuple[str, Decimal, int]]:
        """Per invocation id: spend and call count, in first-seen order."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT invocation_id, cost_usd FROM calls ORDER BY id ASC"
            ).fetchall()
        grouped: dict[str, list[Decimal]] = {}
        order: list[str] = []
        for row in rows:
            invocation_id = row["invocation_id"]
            if invocation_id not in grouped:
                grouped[invocation_id] = []
                order.append(invocation_id)
            grouped[invocation_id].append(Decimal(row["cost_usd"]))
        spent: list[tuple[str, Decimal, int]] = []
        for invocation_id in order:
            parts = grouped[invocation_id]
            total = quantize_usd(sum(parts, Decimal(0)))
            spent.append((invocation_id, total, len(parts)))
        return spent

    def latest_alert(self) -> AlertRow | None:
        """Most recent alert, if any."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT created_at, level, spent_usd, ceiling_usd, message, thread_id, path
                FROM alerts ORDER BY id DESC LIMIT 1
                """
            ).fetchone()
        if row is None:
            return None
        return AlertRow(
            created_at=row["created_at"],
            level=row["level"],
            spent_usd=row["spent_usd"],
            ceiling_usd=row["ceiling_usd"],
            message=row["message"],
            thread_id=row["thread_id"],
            path=row["path"],
        )

    def latest_reconciliation(self) -> ReconciliationRow | None:
        """Most recent LangSmith reconciliation, if any."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT created_at, thread_id, invocation_id, langsmith_run_id,
                       local_cost_usd, langsmith_cost_usd, status, detail
                FROM reconciliations ORDER BY id DESC LIMIT 1
                """
            ).fetchone()
        if row is None:
            return None
        return ReconciliationRow(
            created_at=row["created_at"],
            thread_id=row["thread_id"],
            invocation_id=row["invocation_id"],
            langsmith_run_id=row["langsmith_run_id"],
            local_cost_usd=row["local_cost_usd"],
            langsmith_cost_usd=row["langsmith_cost_usd"],
            status=row["status"],
            detail=row["detail"],
        )

    def _sum(self, sql: str, params: tuple[object, ...] = ()) -> Decimal:
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        total = sum((Decimal(row["cost_usd"]) for row in rows), Decimal(0))
        return quantize_usd(total)
