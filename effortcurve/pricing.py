"""Token pricing -> USD cost.

Prices are USD per 1,000,000 tokens. THESE CHANGE OFTEN - treat the built-in
table as a starting point and override it with a YAML/JSON file (see
``pricing.yaml``) or per-call ``prices=``. Cost is always computed from
input_tokens + output_tokens so reasoning/thinking tokens (which every current
API counts inside output) are never double-charged.
"""

from __future__ import annotations

import os
from typing import Optional

# (input_per_mtok, output_per_mtok) in USD. Illustrative defaults - verify
# against current provider pricing pages before trusting cost numbers.
DEFAULT_PRICES: dict[str, tuple[float, float]] = {
    # OpenAI (example figures)
    "gpt-5.1":            (1.25, 10.00),
    "gpt-5.1-mini":       (0.25, 2.00),
    # Anthropic (example figures)
    "claude-opus-4-8":    (5.00, 25.00),
    "claude-sonnet-4-6":  (3.00, 15.00),
    "claude-haiku-4-5":   (1.00, 5.00),
    # Mock backend is free.
    "mock-sim-1":         (0.50, 1.50),
}

# Substring fallbacks for deployment names that don't match exactly
# (e.g. an Azure deployment called "my-gpt51-eastus2").
_FALLBACK_KEYS = ("gpt-5.1", "opus-4-8", "sonnet-4-6", "haiku-4-5", "mock")


def load_prices(path: Optional[str] = None) -> dict[str, tuple[float, float]]:
    """Return the default table merged with an optional YAML/JSON override."""
    prices = dict(DEFAULT_PRICES)
    if path and os.path.exists(path):
        import yaml
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        for model, pair in data.items():
            prices[model] = (float(pair[0]), float(pair[1]))
    return prices


def _resolve(model: str, prices: dict[str, tuple[float, float]]) -> Optional[tuple[float, float]]:
    if model in prices:
        return prices[model]
    low = model.lower()
    # Forward match only: a known price KEY must appear in the model/deployment
    # name (e.g. "prod-gpt-5.1-mini-x" contains "gpt-5.1-mini"). Reverse matching
    # is intentionally avoided - it would let a generic id like "gpt-5" resolve to
    # an arbitrary longer key. Among matches, the LONGEST (most specific) wins.
    matches = [(known, pair) for known, pair in prices.items()
               if known.lower() in low]
    if matches:
        matches.sort(key=lambda kp: len(kp[0]), reverse=True)
        return matches[0][1]
    # Last resort: coarse family token, again preferring the most specific key.
    for token in _FALLBACK_KEYS:
        if token in low:
            cand = [(k, p) for k, p in prices.items() if token in k.lower()]
            if cand:
                cand.sort(key=lambda kp: len(kp[0]), reverse=True)
                return cand[0][1]
    return None


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    prices: Optional[dict[str, tuple[float, float]]] = None,
) -> float:
    """USD cost for one call. Returns 0.0 if the model price is unknown."""
    prices = prices or DEFAULT_PRICES
    pair = _resolve(model, prices)
    if pair is None:
        return 0.0
    pin, pout = pair
    return (input_tokens / 1_000_000.0) * pin + (output_tokens / 1_000_000.0) * pout
