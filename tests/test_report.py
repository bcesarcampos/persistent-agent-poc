"""Local cost report. No network and no LangSmith client."""

from __future__ import annotations

import ast
import json
from decimal import Decimal
from pathlib import Path

from poc_agent.cli import main
from poc_agent.ledger import Ledger
from poc_agent.pricing import format_usd
from poc_agent.report import render
from tests.fakes import make_settings

ROOT = Path(__file__).resolve().parents[1]
_POINTS = (
    "before-first-get",
    "after-first-feed-before-next-model-call",
    "before-second-get",
    "after-both-feeds-before-summary",
    "second-interrupt-then-summary",
)


def _call(ledger: Ledger, invocation_id: str, cost: str) -> None:
    ledger.record_call(
        thread_id="thread-1",
        invocation_id=invocation_id,
        model="claude-haiku-5-5",
        input_tokens=10,
        output_tokens=5,
        cache_read_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_write_other_tokens=0,
        cost_usd=Decimal(cost),
        estimated=False,
        langsmith_run_id=None,
    )


def _trigger(ledger: Ledger, *, reused: int, paid: int) -> None:
    ledger.record_trigger(
        schedule_id="research-watcher",
        thread_id="thread-1",
        content_hash="abc",
        reused=reused,
        paid=paid,
        output_path="summary.md",
        detail="{}",
    )


def test_report_lists_each_invocation_and_matches_the_ledger_total(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _call(ledger, "inv-a", "1.25")
    _call(ledger, "inv-b", "0.50")
    _call(ledger, "inv-a", "0.25")
    text = render(settings, ledger, tmp_path / "resume_results.json")
    assert "invocation=inv-a spent_usd=1.50000000 calls=2" in text
    assert "invocation=inv-b spent_usd=0.50000000 calls=1" in text
    assert f"spent_usd={format_usd(ledger.total_usd())}" in text
    assert "spent_usd=2.00000000" in text


def test_report_prints_reuse_rate_from_schedule_triggers(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    for _ in range(9):
        _trigger(ledger, reused=1, paid=0)
    _trigger(ledger, reused=0, paid=1)
    text = render(settings, ledger, tmp_path / "missing-resume.json")
    assert "reuse_rate=9/10" in text


def test_report_handles_missing_reuse_and_resume_evidence(tmp_path) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    empty = render(settings, ledger, tmp_path / "missing-resume.json")
    assert "spent_usd=0.00000000" in empty
    assert "reuse_rate=unavailable" in empty
    assert "resume_results=unavailable" in empty

    points = [
        {"name": name, "passed": True, "repeated_paid_steps": 0}
        for name in _POINTS
    ]
    resume_path = tmp_path / "resume_results.json"
    resume_path.write_text(json.dumps({"points": points}) + "\n", encoding="utf-8")
    text = render(settings, ledger, resume_path)
    assert text.count("pass=true") == 5
    assert "repeated_paid_steps=0" in text
    assert "resume_points=5/5" in text
    for name in _POINTS:
        assert f"resume={name} pass=true" in text


def test_langsmith_figures_come_from_the_query_file_only(tmp_path, monkeypatch, capsys) -> None:
    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    ledger.record_reconciliation(
        thread_id="thread-1",
        invocation_id="inv-a",
        langsmith_run_id="run-1",
        local_cost_usd=Decimal("1.00"),
        langsmith_cost_usd=Decimal("7.77777777"),
        status="reconciled",
        detail="not a substitute for the live query",
    )
    absent = render(settings, ledger, tmp_path / "missing-resume.json")
    assert "langsmith=not_queried" in absent
    assert "7.77777777" not in absent
    assert "source=langsmith_query" not in absent

    payload = {
        "source": "langsmith_query",
        "langsmith_total_usd": "0.12500000",
        "run_count": 4,
    }
    (tmp_path / "langsmith_cost.json").write_text(json.dumps(payload) + "\n", encoding="utf-8")
    present = render(settings, ledger, tmp_path / "missing-resume.json")
    assert "source=langsmith_query" in present
    assert "langsmith_total_usd=0.12500000" in present
    assert "langsmith_run_count=4" in present
    assert "7.77777777" not in present

    tree = ast.parse((ROOT / "src" / "poc_agent" / "report.py").read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module.split(".")[0])
    assert "langsmith" not in imported

    import langsmith

    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("poc-agent report constructed a LangSmith client")

    monkeypatch.setattr(langsmith, "Client", _refuse)
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    code = main(["report"], load_env=False)
    captured = capsys.readouterr()
    assert code == 0
    assert "source=langsmith_query" in captured.out
    assert "langsmith_total_usd=0.12500000" in captured.out


def test_report_command_exits_zero_when_the_ledger_is_at_stop(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    _call(ledger, "inv-stop", "45")
    code = main(["report"], load_env=False)
    captured = capsys.readouterr()
    assert code == 0
    assert "status=stop" in captured.out
    assert "ceiling_usd=50.00000000" in captured.out


def test_cost_and_report_print_pending_reconciliation(tmp_path, monkeypatch, capsys) -> None:
    from poc_agent.guard import cost_report

    settings = make_settings(tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    ledger.record_reconciliation(
        thread_id="thread-1",
        invocation_id="inv-pending",
        langsmith_run_id="run-1",
        local_cost_usd=Decimal("0.35"),
        langsmith_cost_usd=Decimal(0),
        status="pending",
        detail="LangSmith total_cost 0.00000000 is not ready; local 0.35000000",
    )
    report = cost_report(settings, ledger)
    assert "latest_reconciliation=pending" in report
    assert "mismatch" not in report
    rendered = render(settings, ledger, tmp_path / "missing-resume.json")
    assert "latest_reconciliation=pending" in rendered
    assert "mismatch" not in rendered

    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    assert main(["cost"], load_env=False) == 0
    cost_out = capsys.readouterr().out
    assert "latest_reconciliation=pending" in cost_out
    assert "mismatch" not in cost_out
    assert main(["report"], load_env=False) == 0
    report_out = capsys.readouterr().out
    assert "latest_reconciliation=pending" in report_out
    assert "mismatch" not in report_out
