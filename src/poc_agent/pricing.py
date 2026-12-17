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
id (``claude-haiku-5-5-20251001`` prices as ``claude-haiku-5-5``).

This POC allowlists only ``claude-haiku-5-5`` (and a dated snapshot of that
id). The other rows stay in the table so the prices are documented, and
``ensure_model_allowed`` refuses them until the owner approves a code change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

PRICE_QUANTUM = Decimal("0.00000001")
"""Recorded costs are rounded to this increment (one hundred-millionth of a dollar)."""

# Default ChatAnthropic max_tokens. POC_MAX_OUTPUT_TOKENS overrides it.
# Haiku 5.5 bills adaptive thinking against this same limit, so 2,048 cut a
# normal summary off mid-sentence. 8,192 leaves room for that thinking and a
# finished summary. The guard prices whatever value is configured, and the
# model itself rejects a max_tokens above MAX_OUTPUT_TOKEN_LIMIT.
MAX_OUTPUT_TOKENS = 8_192
MAX_OUTPUT_TOKEN_LIMIT = 128_000
# The only model this POC will call. Other priced ids need owner approval.
ALLOWED_MODEL_ID = "claude-haiku-5-5"

_SNAPSHOT_SUFFIX = re.compile(r"^(?P<base>.+)-\d{8}$")


class UnknownModelError(ValueError):
    """The model id is not in the pinned price table."""


class ModelNotAllowedError(ValueError):
    """The model is priced, but one worst-case call does not fit under the ceiling."""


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

# Current Claude API ids only. Dated snapshots resolve to these rows.
# Claude 4.x and earlier point releases are omitted on purpose.
PRICES: dict[str, ModelRates] = {
    "claude-haiku-5-5": _rates(
        "0.10",
        "0.50",
        "0.125",
        "0.20",
        "0.01",
        long_context_after=100_000,
        long_context=_HAIKU_55_LONG,
    ),
    "claude-sonnet-5-5": _rates("2", "10", "2.50", "4", "0.10"),
    "claude-opus-5-5": _rates("4", "20", "5", "8", "0.20"),
    "claude-fable-5-2": _rates("8", "40", "10", "16", "0.20"),
}


def quantize_usd(amount: Decimal) -> Decimal:
    """Round a dollar amount to the ledger's precision."""
    return amount.quantize(PRICE_QUANTUM)


def format_usd(amount: Decimal) -> str:
    """Format a dollar amount as a fixed-point string."""
    return f"{quantize_usd(amount):f}"


def canonical_model_id(model_id: str) -> str:
    """Return the table key for ``model_id``, including a dated snapshot suffix.

    Raises:
        UnknownModelError: The id is not in ``PRICES``.
    """
    key = model_id.strip()
    if key in PRICES:
        return key
    snapshot = _SNAPSHOT_SUFFIX.match(key)
    if snapshot is not None and snapshot.group("base") in PRICES:
        return snapshot.group("base")
    known = ", ".join(sorted(PRICES))
    raise UnknownModelError(
        f"No pinned price for model {model_id!r}. Add it to src/poc_agent/pricing.py. Known ids: {known}"
    )


def lookup_rates(model_id: str) -> ModelRates:
    """Return the pinned rates for ``model_id``.

    Raises:
        UnknownModelError: The id is not in ``PRICES`` and is not a dated
            snapshot of an id that is.
    """
    return PRICES[canonical_model_id(model_id)]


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


def rates_for_prompt(model_id: str, prompt_tokens: int) -> ModelRates:
    """Return the tier that applies to a prompt of ``prompt_tokens`` input tokens."""
    rates = lookup_rates(model_id)
    if (
        rates.long_context is not None
        and rates.long_context_after is not None
        and prompt_tokens > rates.long_context_after
    ):
        return rates.long_context
    return rates


def worst_case_call_usd(
    model_id: str,
    *,
    max_input_tokens: int,
    max_output_tokens: int,
) -> Decimal:
    """Upper bound for one call that uses the full input cap and ``max_tokens``.

    Input is priced at the 1-hour cache-write rate, the highest input-side
    rate on the row. Haiku's long-context tier applies only when the cap is
    over 100,000 tokens. Output uses the output rate. This is not a discount.
    """
    if max_input_tokens < 0 or max_output_tokens < 0:
        msg = "token caps must be >= 0"
        raise ValueError(msg)
    rates = rates_for_prompt(model_id, max_input_tokens)
    total = _per_million(max_input_tokens, rates.cache_write_1h_per_mtok) + _per_million(
        max_output_tokens, rates.output_per_mtok
    )
    return quantize_usd(total)


def ensure_model_allowed(
    model_id: str,
    *,
    ceiling: Decimal,
    stop_ratio: Decimal,
    max_input_tokens: int,
    max_output_tokens: int,
) -> Decimal:
    """Refuse every model except ``claude-haiku-5-5``, and a Haiku call that cannot fit.

    Other ids in ``PRICES`` stay documented and are refused until the owner
    approves a code change. A dated ``claude-haiku-5-5-YYYYMMDD`` snapshot is
    the same allowlisted model.

    Returns the worst-case cost when the model is allowed.

    Raises:
        UnknownModelError: ``model_id`` is not in the price table.
        ModelNotAllowedError: The id is priced but not allowlisted, or one
            capped Haiku call could cross from the stop line to the ceiling.
    """
    canonical = canonical_model_id(model_id)
    if canonical != ALLOWED_MODEL_ID:
        raise ModelNotAllowedError(
            f"{model_id} is priced in src/poc_agent/pricing.py but is not allowlisted "
            "for this POC. Using it needs owner approval and a code change to "
            f"ALLOWED_MODEL_ID. The allowlisted model is {ALLOWED_MODEL_ID}."
        )
    worst = worst_case_call_usd(
        model_id,
        max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
    )
    stop_at = ceiling * stop_ratio
    margin = ceiling - stop_at
    if worst > margin:
        raise ModelNotAllowedError(
            f"{model_id} is not allowlisted at these limits. One call at "
            f"{max_input_tokens} input tokens and {max_output_tokens} output tokens "
            f"costs up to {format_usd(worst)} USD, and the margin between the stop "
            f"line ({format_usd(stop_at)} USD) and the ceiling ({format_usd(ceiling)} USD) "
            f"is {format_usd(margin)} USD. Use claude-haiku-5-5 or lower POC_MAX_INPUT_TOKENS."
        )
    return worst
