"""Command line for the research watcher.

``poc-agent run --thread <id>`` resumes that checkpoint thread and writes a
summary under the data directory. ``poc-agent cost`` prints spend versus the
ceiling and does not call a model. ``poc-agent report`` adds per-invocation
spend, reuse, resume evidence, and LangSmith figures from a local file. It
does not call LangSmith. ``poc-agent schedule --once --thread <id>`` runs one
tick and exits. Cron holds the clock; this process does not.
"""

from __future__ import annotations

import argparse
import sys

from poc_agent.agent import DEFAULT_JOB, MissingCredentialError, run_thread, smoke_call
from poc_agent.config import ConfigError, Settings, load_dotenv
from poc_agent.guard import CostCeilingError, cost_report
from poc_agent.ledger import Ledger
from poc_agent.pricing import ModelNotAllowedError, UnknownModelError
from poc_agent.report import render
from poc_agent.schedule import tick

FEED_FAILURE_EXIT = 3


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
    subparsers.add_parser(
        "report",
        help="print spend, reuse, resume results, and saved LangSmith figures",
    )

    schedule_parser = subparsers.add_parser(
        "schedule",
        help="run one research tick and exit (a local crontab calls this)",
    )
    schedule_parser.add_argument(
        "--once",
        action="store_true",
        required=True,
        help="run exactly one tick and exit",
    )
    schedule_parser.add_argument("--thread", required=True, help="checkpoint thread id")
    schedule_parser.add_argument(
        "--job",
        default=DEFAULT_JOB,
        help="user message when the tick calls the model (default: the summary job)",
    )
    subparsers.add_parser(
        "smoke",
        help="one short live model call to verify the API key and the cost guard",
    )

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

    if args.command == "report":
        ledger = Ledger(settings.data_dir / "cost_ledger.sqlite")
        sys.stdout.write(render(settings, ledger, settings.data_dir / "resume_results.json"))
        return 0

    try:
        if args.command == "smoke":
            smoked = smoke_call(settings)
        elif args.command == "schedule":
            scheduled = tick(settings=settings, thread_id=args.thread, job=args.job)
        else:
            result = run_thread(settings=settings, thread_id=args.thread, job=args.job)
    except CostCeilingError:
        return 2
    except (MissingCredentialError, ConfigError, UnknownModelError, ModelNotAllowedError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.command == "schedule":
        output = "" if scheduled.output_path is None else str(scheduled.output_path)
        feed_failed = (not scheduled.reused and not scheduled.paid) or bool(scheduled.feed_failures)
        if not scheduled.reused and not scheduled.paid:
            print(scheduled.detail, file=sys.stderr)
        for line in scheduled.feed_failures:
            print(line, file=sys.stderr)
        sys.stdout.write(
            "\n".join(
                [
                    f"thread_id={scheduled.thread_id}",
                    f"output={output}",
                    f"reused={str(scheduled.reused).lower()}",
                    f"paid={str(scheduled.paid).lower()}",
                ]
            )
            + "\n"
        )
        return FEED_FAILURE_EXIT if feed_failed else 0

    if args.command == "smoke":
        sys.stdout.write(
            "\n".join(
                [
                    f"smoke={smoked.text}",
                    f"cost_usd={smoked.cost_usd}",
                    f"total_spent_usd={smoked.total_spent_usd}",
                ]
            )
            + "\n"
        )
        return 0

    if result.feed_failures:
        for line in result.feed_failures:
            print(line, file=sys.stderr)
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
    return FEED_FAILURE_EXIT if result.feed_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
