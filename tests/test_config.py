"""Hard limits on the ceiling and the stop ratio."""

from __future__ import annotations

import pytest

from poc_agent.config import ConfigError, Settings


def test_ceiling_cannot_exceed_50(monkeypatch) -> None:
    monkeypatch.setenv("POC_COST_CEILING_USD", "50")
    Settings.from_env()
    monkeypatch.setenv("POC_COST_CEILING_USD", "50.01")
    with pytest.raises(ConfigError, match="cannot be above 50"):
        Settings.from_env()


def test_stop_ratio_cannot_exceed_0_90(monkeypatch) -> None:
    monkeypatch.setenv("POC_COST_STOP_RATIO", "0.90")
    Settings.from_env()
    monkeypatch.setenv("POC_COST_STOP_RATIO", "0.91")
    with pytest.raises(ConfigError, match="cannot be above 0.90"):
        Settings.from_env()


def test_output_cap_defaults_to_8192_and_rejects_the_model_maximum_plus_one(monkeypatch) -> None:
    monkeypatch.delenv("POC_MAX_OUTPUT_TOKENS", raising=False)
    assert Settings.from_env().max_output_tokens == 8192
    monkeypatch.setenv("POC_MAX_OUTPUT_TOKENS", "128000")
    assert Settings.from_env().max_output_tokens == 128_000
    monkeypatch.setenv("POC_MAX_OUTPUT_TOKENS", "128001")
    with pytest.raises(ConfigError, match="POC_MAX_OUTPUT_TOKENS"):
        Settings.from_env()
    monkeypatch.setenv("POC_MAX_OUTPUT_TOKENS", "0")
    with pytest.raises(ConfigError, match="greater than 0"):
        Settings.from_env()


def test_warn_ratio_must_be_below_the_stop_ratio(monkeypatch) -> None:
    monkeypatch.setenv("POC_COST_STOP_RATIO", "0.90")
    monkeypatch.setenv("POC_COST_WARN_RATIO", "0.90")
    with pytest.raises(ConfigError, match="POC_COST_WARN_RATIO"):
        Settings.from_env()
