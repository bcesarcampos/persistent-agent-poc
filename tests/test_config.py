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


def test_warn_ratio_must_be_below_the_stop_ratio(monkeypatch) -> None:
    monkeypatch.setenv("POC_COST_STOP_RATIO", "0.90")
    monkeypatch.setenv("POC_COST_WARN_RATIO", "0.90")
    with pytest.raises(ConfigError, match="POC_COST_WARN_RATIO"):
        Settings.from_env()
