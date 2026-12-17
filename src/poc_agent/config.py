"""Environment configuration. Secrets are read from the process environment only."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from poc_agent.pricing import MAX_OUTPUT_TOKEN_LIMIT, MAX_OUTPUT_TOKENS

DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_CEILING_USD = Decimal(50)
MAX_CEILING_USD = Decimal(50)
DEFAULT_RUN_CAP_USD = Decimal(2)
DEFAULT_WARN_RATIO = Decimal("0.75")
DEFAULT_STOP_RATIO = Decimal("0.90")
MAX_STOP_RATIO = Decimal("0.90")
DEFAULT_MAX_INPUT_TOKENS = 100_000
DEFAULT_MAX_OUTPUT_TOKENS = MAX_OUTPUT_TOKENS
DEFAULT_DATA_DIR = Path("data")

_THREAD_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class ConfigError(ValueError):
    """An environment value is missing or not usable."""


@dataclass(frozen=True)
class Settings:
    """Non-secret defaults plus whatever the environment provided."""

    anthropic_api_key: str
    anthropic_model: str
    langsmith_api_key: str
    langsmith_tracing: bool
    langsmith_project: str
    cost_ceiling_usd: Decimal
    run_cost_cap_usd: Decimal
    warn_ratio: Decimal
    stop_ratio: Decimal
    max_input_tokens: int
    max_output_tokens: int
    data_dir: Path

    @classmethod
    def from_env(cls) -> Settings:
        """Build settings from the current environment."""
        ceiling = _decimal("POC_COST_CEILING_USD", DEFAULT_CEILING_USD)
        run_cap = _decimal("POC_RUN_COST_CAP_USD", DEFAULT_RUN_CAP_USD)
        warn_ratio = _decimal("POC_COST_WARN_RATIO", DEFAULT_WARN_RATIO)
        stop_ratio = _decimal("POC_COST_STOP_RATIO", DEFAULT_STOP_RATIO)
        if ceiling <= 0:
            raise ConfigError("POC_COST_CEILING_USD must be greater than 0")
        if ceiling > MAX_CEILING_USD:
            raise ConfigError("POC_COST_CEILING_USD cannot be above 50")
        if run_cap <= 0:
            raise ConfigError("POC_RUN_COST_CAP_USD must be greater than 0")
        if stop_ratio > MAX_STOP_RATIO:
            raise ConfigError("POC_COST_STOP_RATIO cannot be above 0.90")
        if not (Decimal(0) < warn_ratio < stop_ratio <= Decimal(1)):
            raise ConfigError("Require 0 < POC_COST_WARN_RATIO < POC_COST_STOP_RATIO <= 1")
        max_input_tokens = _positive_int("POC_MAX_INPUT_TOKENS", DEFAULT_MAX_INPUT_TOKENS)
        max_output_tokens = _positive_int("POC_MAX_OUTPUT_TOKENS", DEFAULT_MAX_OUTPUT_TOKENS)
        if max_output_tokens > MAX_OUTPUT_TOKEN_LIMIT:
            raise ConfigError(
                f"POC_MAX_OUTPUT_TOKENS cannot be above {MAX_OUTPUT_TOKEN_LIMIT}"
            )
        data_dir = Path(os.environ.get("POC_DATA_DIR", "") or DEFAULT_DATA_DIR)
        tracing = os.environ.get("LANGSMITH_TRACING", "") == "true"
        return cls(
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            anthropic_model=os.environ.get("ANTHROPIC_MODEL", "") or DEFAULT_MODEL,
            langsmith_api_key=os.environ.get("LANGSMITH_API_KEY", ""),
            langsmith_tracing=tracing,
            langsmith_project=os.environ.get("LANGSMITH_PROJECT", ""),
            cost_ceiling_usd=ceiling,
            run_cost_cap_usd=run_cap,
            warn_ratio=warn_ratio,
            stop_ratio=stop_ratio,
            max_input_tokens=max_input_tokens,
            max_output_tokens=max_output_tokens,
            data_dir=data_dir,
        )


def load_dotenv(path: Path | None = None) -> None:
    """Load ``KEY=VALUE`` lines from ``.env`` without overriding existing variables.

    Values are not logged. A missing file is ignored.
    """
    file = path or Path.cwd() / ".env"
    if not file.is_file():
        return
    for raw in file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        os.environ[key] = value.strip().strip('"').strip("'")


def validate_thread_id(thread_id: str) -> str:
    """Return ``thread_id`` when it is safe to use as a directory name.

    Raises:
        ConfigError: The id is empty or contains characters other than
            letters, digits, ``.``, ``_``, and ``-``.
    """
    if not _THREAD_ID.fullmatch(thread_id):
        raise ConfigError(
            "thread id must be 1-64 characters of letters, digits, '.', '_' or '-', "
            "and must start with a letter or digit"
        )
    return thread_id


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a positive integer, got {raw!r}") from exc
    if value <= 0:
        raise ConfigError(f"{name} must be greater than 0")
    return value


def _decimal(name: str, default: Decimal) -> Decimal:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise ConfigError(f"{name} must be a decimal number, got {raw!r}") from exc
