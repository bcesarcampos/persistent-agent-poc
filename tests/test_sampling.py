"""The live Anthropic request must not include sampling parameters."""

from __future__ import annotations

from langchain_core.messages import HumanMessage

from poc_agent.agent import _anthropic_model
from tests.fakes import make_settings

_SAMPLING = ("temperature", "top_p", "top_k")


def _payload(model_id: str, tmp_path) -> dict:
    settings = make_settings(tmp_path, anthropic_model=model_id, anthropic_api_key="test-key")
    model = _anthropic_model(settings)
    return model._get_request_payload([HumanMessage(content="Reply with ok.")])


def test_haiku_payload_has_no_sampling_params(tmp_path) -> None:
    payload = _payload("claude-haiku-5-5", tmp_path)
    extra = payload.get("extra_body") or {}
    for name in _SAMPLING:
        assert name not in payload
        assert name not in extra
    assert payload["max_tokens"] == 2048


def test_sonnet_payload_has_no_sampling_params(tmp_path) -> None:
    payload = _payload("claude-sonnet-5-5", tmp_path)
    extra = payload.get("extra_body") or {}
    for name in _SAMPLING:
        assert name not in payload
        assert name not in extra
