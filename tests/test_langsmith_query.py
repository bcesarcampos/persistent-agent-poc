"""The LangSmith cost query is mocked. This file does not call LangSmith."""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SENTINEL = "SENTINEL-LANGSMITH-KEY-do-not-print"


def _load():
    path = ROOT / "scripts" / "langsmith_cost_query.py"
    spec = importlib.util.spec_from_file_location("langsmith_cost_query", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Project:
    def __init__(self) -> None:
        self.total_cost = Decimal("0.125")
        self.prompt_cost = Decimal("0.100")
        self.completion_cost = Decimal("0.025")
        self.run_count = 3
        self.total_tokens = 1000
        self.prompt_tokens = 800
        self.completion_tokens = 200


class _FakeClient:
    def __init__(self) -> None:
        self.reads: list[dict[str, object]] = []

    def read_project(self, *, project_name: str, include_stats: bool = False) -> _Project:
        self.reads.append({"project_name": project_name, "include_stats": include_stats})
        return _Project()


def test_one_read_writes_matching_json_and_hides_the_key(tmp_path, monkeypatch, capsys) -> None:
    module = _load()
    client = _FakeClient()
    monkeypatch.setenv("LANGSMITH_API_KEY", _SENTINEL)
    monkeypatch.setenv("LANGSMITH_PROJECT", "persistent-agent-poc")
    monkeypatch.setenv("POC_DATA_DIR", str(tmp_path))
    code = module.main([], load_env=False, client_factory=lambda: client)
    captured = capsys.readouterr()
    assert code == 0
    assert len(client.reads) == 1
    assert client.reads[0] == {"project_name": "persistent-agent-poc", "include_stats": True}
    written = json.loads((tmp_path / "langsmith_cost.json").read_text(encoding="utf-8"))
    assert written == {
        "source": "langsmith_query",
        "project": "persistent-agent-poc",
        "langsmith_total_usd": "0.12500000",
        "prompt_cost_usd": "0.10000000",
        "completion_cost_usd": "0.02500000",
        "run_count": 3,
        "total_tokens": 1000,
        "prompt_tokens": 800,
        "completion_tokens": 200,
    }
    blob = captured.out + captured.err + json.dumps(written)
    assert _SENTINEL not in blob
    assert "source=langsmith_query" in captured.out


def test_unset_key_exits_nonzero_without_calling_the_client(monkeypatch, capsys) -> None:
    module = _load()
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    calls = {"n": 0}

    def factory():  # type: ignore[no-untyped-def]
        calls["n"] += 1
        raise AssertionError("client constructed without LANGSMITH_API_KEY")

    code = module.main([], load_env=False, client_factory=factory)
    captured = capsys.readouterr()
    assert code != 0
    assert calls["n"] == 0
    assert "LANGSMITH_API_KEY" in captured.err
    assert not captured.out


def test_key_on_argv_is_rejected_and_not_printed(monkeypatch, capsys) -> None:
    module = _load()
    monkeypatch.setenv("LANGSMITH_API_KEY", _SENTINEL)
    calls = {"n": 0}

    def factory():  # type: ignore[no-untyped-def]
        calls["n"] += 1
        raise AssertionError("client constructed from an argument")

    code = module.main([f"--api-key={_SENTINEL}"], load_env=False, client_factory=factory)
    captured = capsys.readouterr()
    assert code != 0
    assert calls["n"] == 0
    assert _SENTINEL not in captured.out
    assert _SENTINEL not in captured.err
