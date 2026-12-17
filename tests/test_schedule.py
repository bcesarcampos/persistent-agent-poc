"""Schedule ticks: hash, reuse, failed fetch, and the one-shot CLI.

No network and no live model. Feed HTTP is a fake opener. The model is scripted.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import urllib.error
from decimal import Decimal
from pathlib import Path
from typing import Self

from langchain_core.messages import AIMessage

from poc_agent.cli import main
from poc_agent.feeds import fetch_feed
from poc_agent.ledger import Ledger
from poc_agent.schedule import SCHEDULE_CRON, SCHEDULE_TZ, content_hash, tick
from tests.fakes import ScriptedChatModel, make_settings, usage

REPO_ROOT = Path(__file__).resolve().parents[1]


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

    def __exit__(self, *args: object) -> bool:
        return False


class _Opener:
    def __init__(self, *, arxiv: bytes = b"alpha-body", hackernews: bytes = b"hn-body") -> None:
        self.bodies = {"arxiv": arxiv, "hackernews": hackernews}
        self.fail = False
        self.calls: list[str] = []

    def __call__(self, request, timeout):  # type: ignore[no-untyped-def]
        feed = "arxiv" if "arxiv.org" in request.full_url else "hackernews"
        self.calls.append(feed)
        if self.fail:
            raise urllib.error.URLError("temporary failure")
        return _Body(self.bodies[feed])


def _answer(text: str = "Persistent agents summary.") -> AIMessage:
    return AIMessage(content=text, usage_metadata=usage())


def _record_sample_call(ledger: Ledger, *, invocation_id: str, cost: str) -> None:
    ledger.record_call(
        thread_id="thread-1",
        invocation_id=invocation_id,
        model="claude-haiku-5-5",
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_write_other_tokens=0,
        cost_usd=Decimal(cost),
        estimated=False,
        langsmith_run_id=None,
    )


def test_schedule_trigger_round_trips_without_changing_spend(tmp_path) -> None:
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    assert ledger.total_usd() == Decimal(0)
    assert ledger.call_count() == 0
    ledger.record_trigger(
        schedule_id="research-watcher",
        thread_id="thread-1",
        content_hash="abc123",
        reused=1,
        paid=0,
        output_path="data/runs/thread-1/out.md",
        detail='{"feeds": {"arxiv": "abc123"}}',
    )
    row = ledger.list_triggers()[0]
    assert row.reused == 1
    assert row.paid == 0
    assert row.content_hash == "abc123"
    assert row.output_path == "data/runs/thread-1/out.md"
    assert ledger.total_usd() == Decimal(0)
    assert ledger.call_count() == 0

    _record_sample_call(ledger, invocation_id="paid", cost="1.25")
    spent = ledger.total_usd()
    ledger.record_trigger(
        schedule_id="research-watcher",
        thread_id="thread-1",
        content_hash="def456",
        reused=0,
        paid=1,
        output_path="data/runs/thread-1/next.md",
        detail=None,
    )
    assert ledger.list_triggers()[1].paid == 1
    assert ledger.list_triggers()[1].reused == 0
    assert ledger.total_usd() == spent
    assert ledger.call_count() == 1


def test_content_hash_is_stable_sha256() -> None:
    opener = _Opener(arxiv=b"same-body")
    first = content_hash("arxiv", opener=opener)
    second = content_hash("arxiv", opener=opener)
    text = fetch_feed("arxiv", opener=_Opener(arxiv=b"same-body"))
    assert first == second
    assert first == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert len(first) == 64


def test_arxiv_feed_level_updated_does_not_change_the_hash() -> None:
    from poc_agent.schedule import canonical_feed_text

    def atom(*, feed_updated: str, entry_updated: str, title: str) -> bytes:
        xml = (
            "<?xml version='1.0' encoding='UTF-8'?>\n"
            "<feed xmlns='http://www.w3.org/2005/Atom'>\n"
            f"  <updated>{feed_updated}</updated>\n"
            "  <entry>\n"
            f"    <title>{title}</title>\n"
            f"    <updated>{entry_updated}</updated>\n"
            '    <link href="https://arxiv.org/abs/2612.12330v1" rel="alternate" type="text/html"/>\n'
            "  </entry>\n"
            "</feed>\n"
        )
        return xml.encode()

    first = atom(
        feed_updated="2026-12-16T00:00:00Z",
        entry_updated="2026-12-08T02:14:45Z",
        title="Persistent agents",
    )
    later_fetch = atom(
        feed_updated="2026-12-17T18:58:38Z",
        entry_updated="2026-12-08T02:14:45Z",
        title="Persistent agents",
    )
    changed_entry = atom(
        feed_updated="2026-12-17T18:58:38Z",
        entry_updated="2026-12-09T02:14:45Z",
        title="Persistent agents",
    )
    changed_title = atom(
        feed_updated="2026-12-17T18:58:38Z",
        entry_updated="2026-12-08T02:14:45Z",
        title="Persistent agents!",
    )
    assert content_hash("arxiv", opener=_Opener(arxiv=first)) == content_hash(
        "arxiv", opener=_Opener(arxiv=later_fetch)
    )
    fetched = fetch_feed("arxiv", opener=_Opener(arxiv=first))
    canonical = canonical_feed_text("arxiv", fetched)
    assert "2026-12-16T00:00:00Z" not in canonical
    assert "2026-12-08T02:14:45Z" in canonical
    assert content_hash("arxiv", opener=_Opener(arxiv=first)) != content_hash(
        "arxiv", opener=_Opener(arxiv=changed_entry)
    )
    assert content_hash("arxiv", opener=_Opener(arxiv=first)) != content_hash(
        "arxiv", opener=_Opener(arxiv=changed_title)
    )
    # The same timestamp text on a non-arXiv feed is still part of the hash.
    assert content_hash("hackernews", opener=_Opener(hackernews=first)) != content_hash(
        "hackernews", opener=_Opener(hackernews=later_fetch)
    )


def test_one_byte_difference_changes_the_hash() -> None:
    same = content_hash("arxiv", opener=_Opener(arxiv=b"abcdef"))
    changed = content_hash("arxiv", opener=_Opener(arxiv=b"abcdeg"))
    assert same != changed


def test_content_hash_uses_the_fetch_feed_return_string() -> None:
    raw = b"hello-world"
    opener = _Opener(arxiv=raw)
    text = fetch_feed("arxiv", opener=opener)
    digest = content_hash("arxiv", opener=_Opener(arxiv=raw))
    assert text.startswith("source_url:")
    assert raw.decode("utf-8") in text
    assert text != raw.decode("utf-8")
    assert digest == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert digest != hashlib.sha256(raw).hexdigest()


def test_schedule_module_does_not_import_model_clients() -> None:
    script = (
        "import poc_agent.schedule\n"
        "import sys\n"
        "bad = [name for name in ('langchain_anthropic', 'deepagents') if name in sys.modules]\n"
        "raise SystemExit(0 if not bad else ','.join(bad))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stdout or completed.stderr


def test_nine_of_ten_identical_ticks_reuse_without_another_model_call(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    model = ScriptedChatModel(responses=[_answer()])
    first = tick(settings=settings, thread_id="thread-1", model=model, opener=opener)
    assert first.paid is True
    assert first.reused is False
    assert first.output_path is not None
    assert first.output_path.is_file()
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    assert ledger.call_count() == 1
    calls_after_paid = len(model.calls)

    for _ in range(9):
        reused = tick(settings=settings, thread_id="thread-1", model=model, opener=opener)
        assert reused.reused is True
        assert reused.paid is False
        assert reused.output_path == first.output_path

    triggers = ledger.list_triggers()
    assert len(triggers) == 10
    assert triggers[0].paid == 1 and triggers[0].reused == 0
    assert all(row.reused == 1 and row.paid == 0 for row in triggers[1:])
    assert sum(row.reused for row in triggers) / len(triggers) >= 0.90
    assert len(model.calls) == calls_after_paid
    assert ledger.call_count() == 1


def test_a_changed_feed_pays_once_and_the_next_tick_reuses(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    models: list[ScriptedChatModel] = []

    def factory() -> ScriptedChatModel:
        model = ScriptedChatModel(responses=[_answer(f"answer {len(models)}")])
        models.append(model)
        return model

    first = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert first.paid is True
    assert len(models) == 1
    same = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert same.reused is True
    assert len(models) == 1
    assert len(models[0].calls) == 1

    opener.bodies["arxiv"] = b"alpha-body-changed"
    changed = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert changed.paid is True
    assert changed.reused is False
    assert len(models) == 2
    assert len(models[1].calls) == 1
    assert changed.output_path != first.output_path

    again = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert again.reused is True
    assert again.output_path == changed.output_path
    assert len(models) == 2
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    assert ledger.call_count() == 2


def test_reuse_does_not_call_the_model_factory_or_add_a_call_row(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    built = {"n": 0}

    def factory() -> ScriptedChatModel:
        built["n"] += 1
        return ScriptedChatModel(responses=[_answer()])

    tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    recorded = ledger.call_count()
    assert built["n"] == 1
    assert recorded == 1
    reused = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert reused.reused is True
    assert built["n"] == 1
    assert ledger.call_count() == recorded


def test_schedule_cli_reuses_on_the_second_invocation(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    fake_opener = _Opener()
    scripted = ScriptedChatModel(responses=[_answer("CLI summary.")])

    from poc_agent.agent import run_thread
    from poc_agent.feeds import fetch_feed as real_fetch

    def _fetch(feed_id, *, opener=None, timeout=15):  # type: ignore[no-untyped-def]
        del opener
        return real_fetch(feed_id, opener=fake_opener, timeout=timeout)

    def _run(*, settings, thread_id, job, model=None, opener=None, **kwargs):  # type: ignore[no-untyped-def]
        del model, opener
        return run_thread(
            settings=settings,
            thread_id=thread_id,
            job=job,
            model=scripted,
            opener=fake_opener,
            **kwargs,
        )

    monkeypatch.setattr("poc_agent.schedule.fetch_feed", _fetch)
    monkeypatch.setattr("poc_agent.schedule.run_thread", _run)

    code = main(["schedule", "--once", "--thread", "thread-1"], load_env=False)
    first = capsys.readouterr()
    assert code == 0
    assert "reused=false" in first.out
    assert "paid=true" in first.out
    second_code = main(["schedule", "--once", "--thread", "thread-1"], load_env=False)
    second = capsys.readouterr()
    assert second_code == 0
    assert "reused=true" in second.out
    assert len(scripted.calls) == 1


def test_failed_fetch_skips_the_model_and_keeps_the_snapshot(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    built = {"n": 0}

    def factory() -> ScriptedChatModel:
        built["n"] += 1
        return ScriptedChatModel(responses=[_answer()])

    first = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert first.paid is True
    ledger = Ledger(tmp_path / "cost_ledger.sqlite")
    snapshot = ledger.list_triggers()[0].content_hash
    calls_before_failure = len(opener.calls)
    opener.fail = True
    failed = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert failed.reused is False
    assert failed.paid is False
    assert failed.output_path is None
    assert built["n"] == 1
    assert ledger.call_count() == 1
    rows = ledger.list_triggers()
    assert rows[-1].reused == 0
    assert rows[-1].paid == 0
    assert rows[-1].content_hash is None
    assert rows[0].content_hash == snapshot
    log_path = tmp_path / "schedule.log"
    assert log_path.is_file()
    log_text = log_path.read_text(encoding="utf-8")
    assert "arxiv" in log_text
    assert "failed" in log_text.lower()
    assert len(opener.calls) > calls_before_failure

    opener.fail = False
    calls_before_retry = len(opener.calls)
    retried = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert retried.reused is True
    assert retried.output_path == first.output_path
    assert built["n"] == 1
    assert len(opener.calls) > calls_before_retry
    assert ledger.list_triggers()[0].content_hash == snapshot


def test_missing_summary_file_is_not_reused(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    built = {"n": 0}

    def factory() -> ScriptedChatModel:
        built["n"] += 1
        return ScriptedChatModel(responses=[_answer(f"answer {built['n']}")])

    first = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert first.output_path is not None
    first.output_path.unlink()
    second = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert second.reused is False
    assert second.paid is True
    assert built["n"] == 2
    assert second.output_path is not None
    assert second.output_path.is_file()
    assert second.output_path != first.output_path


def test_schedule_cli_exits_3_when_a_feed_fails(tmp_path, monkeypatch, capsys) -> None:
    from poc_agent.feeds import FeedFetchError

    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")

    def _fetch(feed_id, *, opener=None, timeout=15):  # type: ignore[no-untyped-def]
        raise FeedFetchError(f"GET failed for feed {feed_id}")

    monkeypatch.setattr("poc_agent.schedule.fetch_feed", _fetch)
    code = main(["schedule", "--once", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 3
    assert "GET failed for feed arxiv" in captured.err
    assert (tmp_path / "schedule.log").is_file()


def test_schedule_cli_exits_2_when_the_cost_guard_stops(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _record_sample_call(Ledger(tmp_path / "cost_ledger.sqlite"), invocation_id="old", cost="45")

    def _fetch(feed_id, *, opener=None, timeout=15):  # type: ignore[no-untyped-def]
        return f"source_url: https://example.test/{feed_id}\n\nbody"

    monkeypatch.setattr("poc_agent.schedule.fetch_feed", _fetch)
    code = main(["schedule", "--once", "--thread", "thread-1"], load_env=False)
    captured = capsys.readouterr()
    assert code == 2
    assert "COST ALERT (stop)" in captured.err


def test_text_block_summary_is_stored_clean_and_reused(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    content = [
        {"type": "thinking", "thinking": "secret thought", "signature": "sig-value"},
        {"type": "text", "text": "Persistent agents summary."},
    ]
    model = ScriptedChatModel(responses=[_answer_content(content)])
    first = tick(settings=settings, thread_id="thread-1", model=model, opener=opener)
    assert first.output_path is not None
    written = first.output_path.read_text(encoding="utf-8")
    assert "Persistent agents summary." in written
    assert "sig-value" not in written
    assert "secret thought" not in written
    records = json.loads((tmp_path / "memory" / "reported.json").read_text(encoding="utf-8"))
    assert records[0]["summary"] == "Persistent agents summary."
    second = tick(settings=settings, thread_id="thread-1", model=model, opener=opener)
    assert second.reused is True
    assert second.paid is False
    assert len(model.calls) == 1


def test_thinking_only_answer_is_not_reused(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    built = {"n": 0}

    def factory() -> ScriptedChatModel:
        built["n"] += 1
        if built["n"] == 1:
            content: str | list[dict[str, str]] = [
                {"type": "thinking", "thinking": "", "signature": "sig-value"}
            ]
        else:
            content = f"answer {built['n']}"
        return ScriptedChatModel(responses=[_answer_content(content)])

    first = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert first.paid is True
    assert first.output_path is not None
    written = first.output_path.read_text(encoding="utf-8")
    assert "sig-value" not in written
    records = json.loads((tmp_path / "memory" / "reported.json").read_text(encoding="utf-8"))
    assert records[0]["summary"] == ""
    second = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert second.reused is False
    assert second.paid is True
    assert built["n"] == 2


def test_list_repr_memory_is_not_reused(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    built = {"n": 0}

    def factory() -> ScriptedChatModel:
        built["n"] += 1
        return ScriptedChatModel(responses=[_answer(f"answer {built['n']}")])

    first = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert first.output_path is not None
    broken = "[{'type': 'thinking', 'thinking': '', 'signature': 'sig-value'}]"
    memory = tmp_path / "memory" / "reported.json"
    records = json.loads(memory.read_text(encoding="utf-8"))
    records[0]["summary"] = broken
    memory.write_text(json.dumps(records), encoding="utf-8")
    assert "sig-value" not in first.output_path.read_text(encoding="utf-8")
    second = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert second.reused is False
    assert second.paid is True
    assert built["n"] == 2


def test_list_repr_summary_file_is_not_reused(tmp_path) -> None:
    settings = make_settings(tmp_path)
    opener = _Opener()
    built = {"n": 0}

    def factory() -> ScriptedChatModel:
        built["n"] += 1
        return ScriptedChatModel(responses=[_answer(f"answer {built['n']}")])

    first = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert first.output_path is not None
    broken = "[{'type': 'text', 'text': 'hidden', 'signature': 'sig-value'}]"
    text = first.output_path.read_text(encoding="utf-8")
    marker = "\n## Answer\n"
    head, _answer_body = text.split(marker, 1)
    first.output_path.write_text(f"{head}{marker}\n{broken}\n", encoding="utf-8")
    (tmp_path / "memory" / "reported.json").unlink()
    second = tick(settings=settings, thread_id="thread-1", model_factory=factory, opener=opener)
    assert second.reused is False
    assert second.paid is True
    assert built["n"] == 2


def _answer_content(content: str | list[dict[str, str]]) -> AIMessage:
    return AIMessage(content=content, usage_metadata=usage())


def test_schedule_runs_at_eight_am_sao_paulo() -> None:
    assert SCHEDULE_TZ == "America/Sao_Paulo"
    assert SCHEDULE_CRON == "0 8 * * *"
