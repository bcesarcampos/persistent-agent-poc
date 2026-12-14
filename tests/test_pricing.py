"""Price-table math. No model and no network."""

from __future__ import annotations

from decimal import Decimal

import pytest

from poc_agent.pricing import (
    MAX_OUTPUT_TOKENS,
    ModelNotAllowedError,
    TokenUsage,
    UnknownModelError,
    cost_usd,
    ensure_model_allowed,
    lookup_rates,
    worst_case_call_usd,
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
    # Sonnet 5.5 1-hour cache write is $4 / MTok, above the $2.50 5-minute rate.
    assert cost_usd("claude-sonnet-5-5", usage) == Decimal(4)


def test_dated_snapshot_uses_the_base_model_row() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=0)
    assert cost_usd("claude-haiku-5-5-20251001", usage) == cost_usd("claude-haiku-5-5", usage)


def test_unknown_model_is_refused() -> None:
    with pytest.raises(UnknownModelError):
        lookup_rates("claude-not-a-model")


def test_cache_tokens_cannot_exceed_input_tokens() -> None:
    usage = TokenUsage(input_tokens=10, cache_read_tokens=11)
    with pytest.raises(ValueError, match="cache tokens"):
        cost_usd("claude-sonnet-5-5", usage)


def test_worst_case_prices_input_at_the_one_hour_cache_write_rate() -> None:
    short = lookup_rates("claude-haiku-5-5")
    expected_short = (
        Decimal(100_000) * short.cache_write_1h_per_mtok
        + Decimal(MAX_OUTPUT_TOKENS) * short.output_per_mtok
    ) / Decimal(1_000_000)
    base_input = (
        Decimal(100_000) * short.input_per_mtok + Decimal(MAX_OUTPUT_TOKENS) * short.output_per_mtok
    ) / Decimal(1_000_000)
    actual = worst_case_call_usd(
        "claude-haiku-5-5",
        max_input_tokens=100_000,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    assert actual == expected_short.quantize(Decimal("0.00000001"))
    assert actual > base_input.quantize(Decimal("0.00000001"))
    assert short.long_context is not None
    long_rates = short.long_context
    expected_long = (
        Decimal(100_001) * long_rates.cache_write_1h_per_mtok
        + Decimal(MAX_OUTPUT_TOKENS) * long_rates.output_per_mtok
    ) / Decimal(1_000_000)
    assert worst_case_call_usd(
        "claude-haiku-5-5",
        max_input_tokens=100_001,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    ) == expected_long.quantize(Decimal("0.00000001"))


def test_only_haiku_is_allowlisted() -> None:
    with pytest.raises(ModelNotAllowedError, match="owner approval"):
        ensure_model_allowed(
            "claude-sonnet-5-5",
            ceiling=Decimal(50),
            stop_ratio=Decimal("0.90"),
            max_input_tokens=100_000,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
    ensure_model_allowed(
        "claude-haiku-5-5",
        ceiling=Decimal(50),
        stop_ratio=Decimal("0.90"),
        max_input_tokens=100_000,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    ensure_model_allowed(
        "claude-haiku-5-5-20251001",
        ceiling=Decimal(50),
        stop_ratio=Decimal("0.90"),
        max_input_tokens=100_000,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )


def test_haiku_is_rejected_when_worst_case_exceeds_the_margin() -> None:
    with pytest.raises(ModelNotAllowedError, match="margin"):
        ensure_model_allowed(
            "claude-haiku-5-5",
            ceiling=Decimal("0.02"),
            stop_ratio=Decimal("0.90"),
            max_input_tokens=100_000,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )


def test_default_model_is_priced() -> None:
    lookup_rates("claude-haiku-5-5")
    lookup_rates("claude-sonnet-5-5")
    lookup_rates("claude-opus-5-5")
    lookup_rates("claude-fable-5-2")
