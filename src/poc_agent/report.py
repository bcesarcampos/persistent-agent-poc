"""Local cost report for ``poc-agent report``.

Reads the ledger, optional resume evidence, and the JSON file written by
``scripts/langsmith_cost_query.py``. Does not call a model and does not
construct a LangSmith client. Ledger reconciliation rows are not a substitute
for that query file.
"""

from __future__ import annotations

import json
from pathlib import Path

from poc_agent.config import Settings
from poc_agent.guard import cost_report
from poc_agent.ledger import Ledger
from poc_agent.pricing import format_usd

_LANGSMITH_FIELDS = (
    ("langsmith_total_usd", "langsmith_total_usd"),
    ("prompt_cost_usd", "prompt_cost_usd"),
    ("completion_cost_usd", "completion_cost_usd"),
    ("run_count", "langsmith_run_count"),
    ("total_tokens", "langsmith_total_tokens"),
    ("prompt_tokens", "langsmith_prompt_tokens"),
    ("completion_tokens", "langsmith_completion_tokens"),
)


def render(settings: Settings, ledger: Ledger, resume_path: Path | None = None) -> str:
    """Text report. Includes every line from ``cost_report`` plus reuse and resume."""
    lines = cost_report(settings, ledger).splitlines()
    for invocation_id, spent, calls in ledger.invocation_spend():
        lines.append(
            f"invocation={invocation_id} spent_usd={format_usd(spent)} calls={calls}"
        )
    lines.append(_reuse_rate(ledger))
    evidence = resume_path if resume_path is not None else settings.data_dir / "resume_results.json"
    lines.extend(_resume_lines(evidence))
    lines.extend(_langsmith_lines(settings.data_dir / "langsmith_cost.json"))
    return "\n".join(lines) + "\n"


def _reuse_rate(ledger: Ledger) -> str:
    rows = ledger.list_triggers()
    if not rows:
        return "reuse_rate=unavailable"
    reused = sum(1 for row in rows if row.reused)
    return f"reuse_rate={reused}/{len(rows)}"


def _resume_lines(path: Path) -> list[str]:
    payload = _read_json(path)
    points = payload.get("points") if isinstance(payload, dict) else None
    if not isinstance(points, list) or not points:
        return ["resume_results=unavailable"]
    lines: list[str] = []
    passing = 0
    for point in points:
        if not isinstance(point, dict):
            lines.append("resume=unknown pass=false repeated_paid_steps=0")
            continue
        name = point.get("name")
        label = name if isinstance(name, str) and name else "unknown"
        repeated = _nonnegative_int(point.get("repeated_paid_steps"))
        passed = point.get("passed") is True and repeated == 0
        if passed:
            passing += 1
        lines.append(
            f"resume={label} pass={str(passed).lower()} repeated_paid_steps={repeated}"
        )
    lines.append(f"resume_points={passing}/{len(points)}")
    return lines


def _langsmith_lines(path: Path) -> list[str]:
    payload = _read_json(path)
    if not isinstance(payload, dict):
        return ["langsmith=not_queried"]
    lines = ["source=langsmith_query"]
    for key, label in _LANGSMITH_FIELDS:
        if key not in payload or payload[key] is None:
            continue
        lines.append(f"{label}={payload[key]}")
    return lines


def _read_json(path: Path) -> object | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None


def _nonnegative_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    if value < 0:
        return 0
    return value
