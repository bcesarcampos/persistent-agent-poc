"""One read-only LangSmith project query.

A person runs this once:

    uv run python scripts/langsmith_cost_query.py

``LANGSMITH_API_KEY`` is read from the environment only (a gitignored ``.env``
is loaded the same way as the CLI). The key is never printed, logged, or
written to ``data/langsmith_cost.json``. The script does not accept arguments,
does not create a dataset, and does not upload ``evals/fixtures/``. CI and
pytest do not run it against LangSmith.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from poc_agent.config import load_dotenv
from poc_agent.pricing import format_usd

DEFAULT_PROJECT = "persistent-agent-poc"


def read_project_spend(client: Any, project: str) -> dict[str, Any]:
    """One ``read_project`` call with stats. No writes to LangSmith."""
    project_result = client.read_project(project_name=project, include_stats=True)
    return {
        "source": "langsmith_query",
        "project": project,
        "langsmith_total_usd": _money(_field(project_result, "total_cost")),
        "prompt_cost_usd": _money(_field(project_result, "prompt_cost")),
        "completion_cost_usd": _money(_field(project_result, "completion_cost")),
        "run_count": _field(project_result, "run_count"),
        "total_tokens": _field(project_result, "total_tokens"),
        "prompt_tokens": _field(project_result, "prompt_tokens"),
        "completion_tokens": _field(project_result, "completion_tokens"),
    }


def main(
    argv: list[str] | None = None,
    *,
    load_env: bool = True,
    client_factory: Callable[[], Any] | None = None,
) -> int:
    """Query once and write ``data/langsmith_cost.json``. Returns a process exit code."""
    if argv is None:
        argv = sys.argv[1:]
    if argv:
        print(
            "This script does not take arguments. Set LANGSMITH_API_KEY in the environment.",
            file=sys.stderr,
        )
        return 1
    if load_env:
        load_dotenv()
    key = os.environ.get("LANGSMITH_API_KEY", "").strip()
    if not key:
        print("LANGSMITH_API_KEY is not set", file=sys.stderr)
        return 1
    project = os.environ.get("LANGSMITH_PROJECT", "").strip() or DEFAULT_PROJECT
    data_dir = Path(os.environ.get("POC_DATA_DIR", "").strip() or "data")
    if client_factory is None:
        from langsmith import Client

        client = Client()
    else:
        client = client_factory()
    figures = read_project_spend(client, project)
    path = data_dir / "langsmith_cost.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(figures, indent=2) + "\n", encoding="utf-8")
    total = figures["langsmith_total_usd"]
    shown = "unavailable" if total is None else total
    sys.stdout.write(
        "\n".join(
            [
                f"wrote={path}",
                f"langsmith_total_usd={shown}",
                f"run_count={figures['run_count']}",
                "source=langsmith_query",
            ]
        )
        + "\n"
    )
    return 0


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _money(value: Any) -> str | None:
    if value is None:
        return None
    return format_usd(Decimal(str(value)))


if __name__ == "__main__":
    raise SystemExit(main())
