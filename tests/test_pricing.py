"""Price-table math. No model and no network."""

from __future__ import annotations

from decimal import Decimal

import pytest

from poc_agent.pricing import (
    ESTIMATED_OUTPUT_TOKENS,
    TokenUsage,
    UnknownModelError,
    cost_usd,
    estimate_next_call_usd,
    lookup_rates,
)


def test_haiku_short_prompt_uses_the_lower_rate() -> None:
    usage = TokenUsage(input_tokens=10_000, output_tokens=10_000)
    # 10_000 * $0.10 + 10_000 * $0.50, per million tokens.
    assert cost_usd("claude-haiku-5-5", usage) == Decimal("0.006")
    at_threshold = TokenUsage(input_tokens=100_000, output_tokens=0)
    assert cost_usd("claude-haiku-5-5", at_threshold) == Decimal("0.01")


def test_haiku_long_prompt_uses_the_higher_rate() -> None:
    usage = TokenUsage(input_tokens=100_001, output_tokens=0)
    assert cost_usd("claude-haiku-5-5", usage) == Decimal("0.05000050")
    million = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    # Long-context rates: $0.50 input + $2.50 output per million tokens.
    assert cost_usd("claude-haiku-5-5", million) == Decimal(3)


def test_sonnet_splits_cache_reads_and_writes_from_uncached_input() -> None:
    usage = TokenUsage(
        input_tokens=1000,
        output_tokens=50,
        cache_read_tokens=800,
        cache_write_5m_tokens=100,
    )
    # 100 uncached * $2 + 800 cache-read * $0.10 + 100 5m-write * $2.50
    # + 50 output * $10, all per million tokens.
    assert cost_usd("claude-sonnet-5-5", usage) == Decimal("0.00103")


def test_unspecified_cache_write_uses_the_higher_write_rate() -> None:
    usage = TokenUsage(input_tokens=1_000_000, cache_write_other_tokens=1_000_000)
    # Haiku 4.5 1-hour cache write is $2 / MTok, above the $1.25 5-minute rate.
    assert cost_usd("claude-haiku-4-5", usage) == Decimal(2)


def test_dated_snapshot_uses_the_base_model_row() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=0)
    assert cost_usd("claude-haiku-4-5-20251001", usage) == cost_usd("claude-haiku-4-5", usage)


def test_unknown_model_is_refused() -> None:
    with pytest.raises(UnknownModelError):
        lookup_rates("claude-not-a-model")


def test_cache_tokens_cannot_exceed_input_tokens() -> None:
    usage = TokenUsage(input_tokens=10, cache_read_tokens=11)
    with pytest.raises(ValueError, match="cache tokens"):
        cost_usd("claude-sonnet-5-5", usage)


def test_estimate_uses_haiku_long_context_rate_and_the_output_cap() -> None:
    rates = lookup_rates("claude-haiku-5-5")
    assert rates.long_context is not None
    expected_input = Decimal(32_000) * rates.long_context.input_per_mtok / Decimal(1_000_000)
    expected_output = (
        Decimal(ESTIMATED_OUTPUT_TOKENS) * rates.long_context.output_per_mtok / Decimal(1_000_000)
    )
    assert estimate_next_call_usd("claude-haiku-5-5") == (expected_input + expected_output).quantize(
        Decimal("0.00000001")
    )


def test_default_model_is_priced() -> None:
    lookup_rates("claude-haiku-5-5")
    lookup_rates("claude-sonnet-5-5")
