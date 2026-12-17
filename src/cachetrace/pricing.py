"""Model token pricing multipliers and cache-invalidation waste estimation."""

from __future__ import annotations

from dataclasses import dataclass

from cachetrace.models import TokenUsage

_ONE_MILLION: float = 1_000_000.0


@dataclass(frozen=True, slots=True)
class ModelRates:
    """Per-million-token USD list rates for prompt-cache cost modeling."""

    display_name: str
    input_per_m: float
    cache_write_per_m: float
    cache_read_per_m: float
    output_per_m: float


DEFAULT_RATES = ModelRates(
    display_name="default-frontier",
    input_per_m=3.00,
    cache_write_per_m=3.75,
    cache_read_per_m=0.30,
    output_per_m=15.00,
)

# Published reference list multipliers (USD per 1M tokens) for offline estimation.
MODEL_CATALOG: dict[str, ModelRates] = {
    "gpt-6.3-astra": ModelRates("GPT-6.3 Astra", 2.50, 2.50, 0.25, 10.00),
    "gpt-6.2-sol": ModelRates("GPT-6.2 Sol", 2.00, 2.00, 0.20, 8.00),
    "codex-mini": ModelRates("Codex Mini", 1.25, 1.25, 0.125, 5.00),
    "claude-opus-5-5": ModelRates("Claude Opus 5.5", 4.00, 5.00, 0.20, 20.00),
    "claude-opus-4-8": ModelRates("Claude Opus 4.8", 4.00, 5.00, 0.20, 20.00),
    "claude-sonnet-5-5": ModelRates("Claude Sonnet 5.5", 3.00, 3.75, 0.30, 15.00),
    "claude-haiku-5-5": ModelRates("Claude Haiku 5.5", 0.80, 1.00, 0.08, 4.00),
}


def resolve_rates(model_name: str) -> tuple[ModelRates, bool]:
    """Return (ModelRates, is_known_model) for an exact or version-suffixed model ID."""
    normalized = model_name.strip().lower().replace("_", "-")
    if not normalized:
        return DEFAULT_RATES, False
    if normalized in MODEL_CATALOG:
        return MODEL_CATALOG[normalized], True
    for key, rates in MODEL_CATALOG.items():
        if normalized.startswith(key) or key in normalized:
            return rates, True
    return DEFAULT_RATES, False


def estimate_turn_cost_usd(usage: TokenUsage, model_name: str) -> float:
    """Compute estimated USD cost for a single turn's token usage."""
    rates, _ = resolve_rates(model_name)
    prompt_cost = (
        usage.input_tokens * rates.input_per_m
        + usage.cache_creation_tokens * rates.cache_write_per_m
        + usage.cache_read_tokens * rates.cache_read_per_m
    )
    output_cost = usage.output_tokens * rates.output_per_m
    return (prompt_cost + output_cost) / _ONE_MILLION


def estimate_bust_waste_usd(
    rebuilt_tokens: int,
    model_name: str,
    *,
    is_cache_write: bool = True,
) -> float:
    """Estimate excess USD burned vs. serving rebuilt_tokens from prompt cache."""
    if rebuilt_tokens <= 0:
        return 0.0
    rates, _ = resolve_rates(model_name)
    paid_rate = rates.cache_write_per_m if is_cache_write else rates.input_per_m
    delta_per_m = max(0.0, paid_rate - rates.cache_read_per_m)
    return (rebuilt_tokens * delta_per_m) / _ONE_MILLION
