"""Pinned Anthropic token prices for the POC cost guard.

Update this table when Anthropic changes list prices. The guard refuses a
model that is not listed here, so a missing row fails closed instead of
recording a zero cost.

Source (retrieved 2026-12-14):
https://platform.claude.com/docs/en/about-claude/pricing

The figures are Claude API list prices in USD per million tokens for global
routing at standard speed. They do not include the batch-API discount, fast
mode, or the 1.1x US-only inference multiplier. This POC does not enable
those options.

Claude Haiku 5.5 bills a higher rate when the prompt is over 100,000 tokens.
Prompt length is the request's total input tokens, including cache reads and
cache writes. Every other model in this table uses one rate for the full
context window.

A trailing ``-YYYYMMDD`` snapshot suffix uses the same row as the unsuffixed
id (``claude-haiku-4-5-20251001`` prices as ``claude-haiku-4-5``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

PRICE_QUANTUM = Decimal("0.00000001")
"""Recorded costs are rounded to this increment (one hundred-millionth of a dollar)."""

# Upper bound assumed before a call, when the real token counts are unknown.
# Output is also the live model's max_tokens, so a call cannot bill more
# output than this estimate. Input is not capped by the API; 32,000 tokens
# covers the system prompt, two short feeds, and a resumed thread. Haiku's
# long-context rate is used for the estimate when that model has one, because
# a long thread could cross 100,000 input tokens.
ESTIMATED_INPUT_TOKENS = 32_000
ESTIMATED_OUTPUT_TOKENS = 2_048

_SNAPSHOT_SUFFIX = re.compile(r"^(?P<base>.+)-\d{8}$")


class UnknownModelError(ValueError):
    """The model id is not in the pinned price table."""


@dataclass(frozen=True)
class ModelRates:
    """USD per million tokens for one Claude model (or one Haiku prompt tier)."""

    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cache_write_5m_per_mtok: Decimal
    cache_write_1h_per_mtok: Decimal
    cache_read_per_mtok: Decimal
    long_context_after: int | None = None
    long_context: ModelRates | None = None


@dataclass(frozen=True)
class TokenUsage:
    """Token counts from one model response.

    ``input_tokens`` is the LangChain total: Anthropic's uncached input plus
    cache reads and cache writes. Those cache counts are also broken out so
    they can be priced at their own rates instead of the base input rate.
    """

    input_tokens: int
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_write_other_tokens: int = 0


def _rates(
    input_per_mtok: str,
    output_per_mtok: str,
    cache_write_5m_per_mtok: str,
    cache_write_1h_per_mtok: str,
    cache_read_per_mtok: str,
    *,
    long_context_after: int | None = None,
    long_context: ModelRates | None = None,
) -> ModelRates:
    return ModelRates(
        input_per_mtok=Decimal(input_per_mtok),
        output_per_mtok=Decimal(output_per_mtok),
        cache_write_5m_per_mtok=Decimal(cache_write_5m_per_mtok),
        cache_write_1h_per_mtok=Decimal(cache_write_1h_per_mtok),
        cache_read_per_mtok=Decimal(cache_read_per_mtok),
        long_context_after=long_context_after,
        long_context=long_context,
    )


_HAIKU_55_LONG = _rates("0.50", "2.50", "0.625", "1", "0.05")

# Keys are Claude API model ids. Dated snapshots are resolved separately.
PRICES: dict[str, ModelRates] = {
    "claude-fable-5-2": _rates("8", "40", "10", "16", "0.20"),
    "claude-fable-5-1": _rates("10", "50", "12.50", "20", "0.25"),
    "claude-fable-5": _rates("10", "50", "12.50", "20", "1"),
    "claude-mythos-5-2": _rates("8", "40", "10", "16", "0.20"),
    "claude-mythos-5-1": _rates("10", "50", "12.50", "20", "0.25"),
    "claude-mythos-5": _rates("10", "50", "12.50", "20", "1"),
    "claude-opus-5-5": _rates("4", "20", "5", "8", "0.20"),
    "claude-opus-5": _rates("5", "25", "6.25", "10", "0.50"),
    "claude-opus-4-8": _rates("5", "25", "6.25", "10", "0.50"),
    "claude-opus-4-7": _rates("5", "25", "6.25", "10", "0.50"),
    "claude-opus-4-6": _rates("5", "25", "6.25", "10", "0.50"),
    "claude-opus-4-5": _rates("5", "25", "6.25", "10", "0.50"),
    "claude-opus-4-1": _rates("15", "75", "18.75", "30", "1.50"),
    "claude-opus-4-0": _rates("15", "75", "18.75", "30", "1.50"),
    "claude-opus-4": _rates("15", "75", "18.75", "30", "1.50"),
    "claude-sonnet-5-5": _rates("2", "10", "2.50", "4", "0.10"),
    "claude-sonnet-5": _rates("2", "10", "2.50", "4", "0.20"),
    "claude-sonnet-4-6": _rates("3", "15", "3.75", "6", "0.30"),
    "claude-sonnet-4-5": _rates("3", "15", "3.75", "6", "0.30"),
    "claude-sonnet-4-0": _rates("3", "15", "3.75", "6", "0.30"),
    "claude-sonnet-4": _rates("3", "15", "3.75", "6", "0.30"),
    "claude-haiku-5-5": _rates(
        "0.10",
        "0.50",
        "0.125",
        "0.20",
        "0.01",
        long_context_after=100_000,
        long_context=_HAIKU_55_LONG,
    ),
    "claude-haiku-4-5": _rates("1", "5", "1.25", "2", "0.10"),
}


def quantize_usd(amount: Decimal) -> Decimal:
    """Round a dollar amount to the ledger's precision."""
    return amount.quantize(PRICE_QUANTUM)


def format_usd(amount: Decimal) -> str:
    """Format a dollar amount as a fixed-point string."""
    return f"{quantize_usd(amount):f}"


def lookup_rates(model_id: str) -> ModelRates:
    """Return the pinned rates for ``model_id``.

    Raises:
        UnknownModelError: The id is not in ``PRICES`` and is not a dated
            snapshot of an id that is.
    """
    key = model_id.strip()
    rates = PRICES.get(key)
    if rates is not None:
        return rates
    snapshot = _SNAPSHOT_SUFFIX.match(key)
    if snapshot is not None:
        rates = PRICES.get(snapshot.group("base"))
        if rates is not None:
            return rates
    known = ", ".join(sorted(PRICES))
    raise UnknownModelError(
        f"No pinned price for model {model_id!r}. Add it to src/poc_agent/pricing.py. Known ids: {known}"
    )


def _per_million(tokens: int, usd_per_mtok: Decimal) -> Decimal:
    if tokens < 0:
        msg = f"token count must be >= 0, got {tokens}"
        raise ValueError(msg)
    return Decimal(tokens) * usd_per_mtok / Decimal(1_000_000)


def cost_usd(model_id: str, usage: TokenUsage) -> Decimal:
    """Price one response from the pinned table.

    Uncached input is ``input_tokens`` minus every cache read and cache write.
    Cache writes that are not split into 5-minute and 1-hour buckets use the
    1-hour write rate, which is the higher of the two, so the ledger does not
    undercount them.

    Raises:
        UnknownModelError: ``model_id`` is not priced.
        ValueError: Cache tokens exceed ``input_tokens`` or a count is negative.
    """
    rates = lookup_rates(model_id)
    prompt_tokens = usage.input_tokens
    if (
        rates.long_context is not None
        and rates.long_context_after is not None
        and prompt_tokens > rates.long_context_after
    ):
        rates = rates.long_context
    cache_write = usage.cache_write_5m_tokens + usage.cache_write_1h_tokens + usage.cache_write_other_tokens
    cached = usage.cache_read_tokens + cache_write
    if cached > usage.input_tokens:
        msg = (
            f"cache tokens ({cached}) exceed input tokens ({usage.input_tokens}) "
            f"for model {model_id}"
        )
        raise ValueError(msg)
    uncached = usage.input_tokens - cached
    total = (
        _per_million(uncached, rates.input_per_mtok)
        + _per_million(usage.cache_read_tokens, rates.cache_read_per_mtok)
        + _per_million(usage.cache_write_5m_tokens, rates.cache_write_5m_per_mtok)
        + _per_million(usage.cache_write_1h_tokens, rates.cache_write_1h_per_mtok)
        + _per_million(usage.cache_write_other_tokens, rates.cache_write_1h_per_mtok)
        + _per_million(usage.output_tokens, rates.output_per_mtok)
    )
    return quantize_usd(total)


def estimate_next_call_usd(model_id: str) -> Decimal:
    """Conservative USD cost of one more model call, before token counts exist.

    Uses ``ESTIMATED_INPUT_TOKENS`` uncached input tokens and
    ``ESTIMATED_OUTPUT_TOKENS`` output tokens. When the model has a
    long-context tier, the estimate uses that higher rate.
    """
    rates = lookup_rates(model_id)
    if rates.long_context is not None:
        rates = rates.long_context
    total = _per_million(ESTIMATED_INPUT_TOKENS, rates.input_per_mtok) + _per_million(
        ESTIMATED_OUTPUT_TOKENS, rates.output_per_mtok
    )
    return quantize_usd(total)
