"""CLI exit codes and the local summary. No network and no live model."""

from __future__ import annotations

from decimal import Decimal
from typing import Self

from langchain_core.messages import AIMessage

from poc_agent.cli import main
from poc_agent.ledger import Ledger
from tests.fakes import ScriptedChatModel, usage


def _use_data_dir(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def test_cost_command_prints_spend_versus_ceiling(tmp_path, monkeypatch, capsys) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    code = main(["cost"], load_env=False)
    captured = capsys.readouterr()
    assert code == 0
    assert "spent_usd=0.00000000" in captured.out
    assert "ceiling_usd=50.00000000" in captured.out
    assert "status=ok" in captured.out


def test_run_exits_nonzero_when_the_ceiling_blocks(tmp_path, monkeypatch, capsys) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    ledger.record_call(
        thread_id="old",
        invocation_id="old",
        model="claude-haiku-5-5",
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_write_other_tokens=0,
        cost_usd=Decimal(45),
        estimated=False,
        langsmith_run_id=None,
    )
    code = main(["run", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 2
    assert "COST ALERT (stop)" in captured.err
    assert (tmp_path / "alerts" / "latest.json").is_file()


def test_run_exits_nonzero_without_an_api_key(tmp_path, monkeypatch, capsys) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    code = main(["run", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 1
    assert "ANTHROPIC_API_KEY" in captured.err


def test_run_rejects_an_unsafe_thread_id(tmp_path, monkeypatch, capsys) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "present")
    code = main(["run", "--thread", "../escape"], load_env=False)
    assert code == 1
    assert "thread id" in capsys.readouterr().err


def test_run_thread_writes_a_local_summary(tmp_path, monkeypatch) -> None:
    from poc_agent.agent import run_thread
    from tests.fakes import make_settings

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="Persistent agents are checkpointed. source_url: https://export.arxiv.org/",
                usage_metadata=usage(),
            )
        ]
    )
    settings = make_settings(tmp_path, anthropic_api_key="present")
    result = run_thread(
        settings=settings,
        thread_id="thread-1",
        job="summarize recent news on persistent AI agents with sources",
        model=model,
    )
    text = result.output_path.read_text(encoding="utf-8")
    assert result.output_path.is_relative_to(tmp_path / "runs" / "thread-1")
    assert "Persistent agents are checkpointed" in text
    assert "invocation_cost_usd:" in text
    assert result.reconciliation_status == "tracing_off"
    assert model.seen_tools
    assert {name for names in model.seen_tools for name in names} == {"read_public_feed"}
    resumed = ScriptedChatModel(
        responses=[AIMessage(content="Still the same thread.", usage_metadata=usage(output_tokens=5))]
    )
    second = run_thread(settings=settings, thread_id="thread-1", job="what did you find?", model=resumed)
    assert "Still the same thread." in second.answer
    # The resumed turn can see the previous user message; it was not a blank thread.
    assert any(getattr(message, "content", "") == "what did you find?" for message in resumed.calls[0])
    assert any(
        "summarize recent news" in str(getattr(message, "content", "")) for message in resumed.calls[0]
    )


def test_large_usage_under_the_stop_line_exits_2(tmp_path, monkeypatch, capsys) -> None:
    from decimal import Decimal

    from poc_agent.agent import run_thread as real_run
    from poc_agent.ledger import Ledger

    _use_data_dir(monkeypatch, tmp_path)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    ledger.record_call(
        thread_id="old",
        invocation_id="old",
        model="claude-haiku-5-5",
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_write_other_tokens=0,
        cost_usd=Decimal(44),
        estimated=False,
        langsmith_run_id=None,
    )
    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="too expensive",
                usage_metadata=usage(input_tokens=10_000_000, output_tokens=100),
            )
        ]
    )

    def _run(*, settings, thread_id, job):  # type: ignore[no-untyped-def]
        return real_run(settings=settings, thread_id=thread_id, job=job, model=model)

    monkeypatch.setattr("poc_agent.cli.run_thread", _run)
    code = main(["run", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 2
    assert "COST ALERT (stop)" in captured.err
    assert "aborted" in captured.err
    assert (tmp_path / "alerts" / "latest.json").is_file()
    assert list((tmp_path / "runs").glob("**/*.md")) == [] if (tmp_path / "runs").exists() else True


def test_run_exits_3_when_a_feed_fails(tmp_path, monkeypatch, capsys) -> None:
    import urllib.error

    from poc_agent.agent import run_thread as real_run

    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "present")

    class _Body:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload
            self.status = 200

        def read(self, size: int = -1) -> bytes:
            if size < 0:
                return self._payload
            return self._payload[:size]

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

    class _Opener:
        def __call__(self, request, timeout):  # type: ignore[no-untyped-def]
            if "arxiv.org" in request.full_url:
                raise urllib.error.URLError("temporary failure")
            return _Body(b"hn-ok")

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "read_public_feed",
                        "args": {"feed_id": "arxiv"},
                        "id": "c1",
                        "type": "tool_call",
                    }
                ],
                usage_metadata=usage(),
            ),
            AIMessage(content="The arxiv feed failed.", usage_metadata=usage()),
        ]
    )

    def _run(*, settings, thread_id, job):  # type: ignore[no-untyped-def]
        return real_run(
            settings=settings,
            thread_id=thread_id,
            job=job,
            model=model,
            opener=_Opener(),
        )

    monkeypatch.setattr("poc_agent.cli.run_thread", _run)
    code = main(["run", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 3
    assert "Error: GET failed for feed arxiv" in captured.err
    assert "thread_id=thread-1" in captured.out


def test_smoke_without_a_key_exits_1(tmp_path, monkeypatch, capsys) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    code = main(["smoke"], load_env=False)
    assert code == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_non_allowlisted_model_is_rejected(tmp_path, monkeypatch, capsys) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "present")
    code = main(["run", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 1
    assert "claude-sonnet-5-5" in captured.err
    assert "owner approval" in captured.err
