"""Keep the suite off the network and away from developer credentials."""

from __future__ import annotations

import socket

import pytest


@pytest.fixture(autouse=True)
def _isolated_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(self: socket.socket, address: object) -> None:
        raise AssertionError(f"network is disabled in tests: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", blocked)
