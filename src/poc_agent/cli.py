"""Command line for the research watcher.

``poc-agent run --thread <id>`` resumes that checkpoint thread and writes a
summary under the data directory. ``poc-agent cost`` prints spend versus the
ceiling and does not call a model.
"""

from __future__ import annotations

import argparse
import sys

from poc_agent.agent import DEFAULT_JOB, MissingCredentialError, run_thread
from poc_agent.config import ConfigError, Settings, load_dotenv
from poc_agent.guard import CostCeilingError, cost_report
from poc_agent.ledger import Ledger
from poc_agent.pricing import UnknownModelError


def main(argv: list[str] | None = None, *, load_env: bool = True) -> int:
    """Run the CLI. Returns a process exit code."""
    if load_env:
        load_dotenv()
    parser = argparse.ArgumentParser(prog="poc-agent")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="run or resume one research thread")
    run_parser.add_argument("--thread", required=True, help="checkpoint thread id")
    run_parser.add_argument(
        "--job",
        default=DEFAULT_JOB,
        help="user message for this turn (default: the persistent-agents summary job)",
    )

    subparsers.add_parser("cost", help="print local spend versus the ceiling")

    args = parser.parse_args(argv)
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.command == "cost":
        ledger = Ledger(settings.data_dir / "cost_ledger.sqlite")
        sys.stdout.write(cost_report(settings, ledger))
        return 0

    try:
        result = run_thread(settings=settings, thread_id=args.thread, job=args.job)
    except CostCeilingError:
        return 2
    except (MissingCredentialError, ConfigError, UnknownModelError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    sys.stdout.write(
        "\n".join(
            [
                f"thread_id={result.thread_id}",
                f"output={result.output_path}",
                f"invocation_cost_usd={result.invocation_cost_usd}",
                f"total_spent_usd={result.total_spent_usd}",
                f"reconciliation={result.reconciliation_status}",
            ]
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
