"""What each model needs in a request, and what a request costs (docs/haiku-5-5-plan.md §3.1).

v1 runs every model listed here. v0 runs only claude-haiku-4-5, with its own constants; the 4.5 profile reuses them, so
v1 on Haiku 4.5 sends v0's request byte for byte. v1's default is Haiku 5.5 since the owner adopted it on 2026-10-18
(evals/reports/haiku-5-5.md §9).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent import MAX_TOKENS, MODEL, PRICE_PER_MTOK      # v0's constants (orchestration/v0 on sys.path)

LEGACY_MODEL = MODEL        # the model of every thread written before the profiles existed
DEFAULT_MODEL = "claude-haiku-5-5"  # v1's default and the harness's; the owner's decision, 2026-10-18 (plan §7)


@dataclass(frozen=True)
class Profile:
    model: str
    max_tokens: int
    request: dict[str, Any]                         # the model's own arguments to messages.create
    prices: dict[str, float]                        # USD per 1M tokens, under v0's usage keys
    long_prices: dict[str, float] | None = None     # for a request whose prompt is over long_threshold tokens
    long_threshold: int = 0

    def cost(self, usage: dict[str, int]) -> float:
        """One request's cost. Its prompt counts input, cache writes and cache reads (the pricing page)."""
        prompt = usage["input"] + usage["cache_write"] + usage["cache_read"]
        prices = self.long_prices if self.long_prices is not None and prompt > self.long_threshold else self.prices
        return sum(usage[k] * prices[k] for k in prices) / 1_000_000


PROFILES = {
    "claude-haiku-4-5": Profile("claude-haiku-4-5", MAX_TOKENS, {"extra_body": {"temperature": 0}}, PRICE_PER_MTOK),
    # The pricing page (platform.claude.com/docs/en/about-claude/pricing, 2026-10-13): one card for a prompt of up to
    # 100,000 tokens, another for a longer one; a cache write costs 1.25x input and a cache read 0.1x, on each card.
    "claude-haiku-5-5": Profile(
        "claude-haiku-5-5", 16_000,                                                    # M3
        {"thinking": {"type": "adaptive", "display": "summarized"},                   # M4
         "output_config": {"effort": "medium"}},                                      # M2
        {"input": 0.10, "cache_write": 0.125, "cache_read": 0.01, "output": 0.50},
        long_prices={"input": 0.50, "cache_write": 0.625, "cache_read": 0.05, "output": 2.50},
        long_threshold=100_000),
}


def profile_for(model: str) -> Profile:
    if model not in PROFILES:
        raise ValueError(f"unknown model {model!r}; v1 runs {', '.join(PROFILES)}")
    return PROFILES[model]
