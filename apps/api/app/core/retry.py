"""
Retry engine.

Policy:
    max_retries       : max attempts after first failure
    backoff_base      : base seconds for exponential delay
    backoff_multiplier: multiplier per attempt
    jitter            : add random ±jitter% to avoid thundering herd
    max_backoff       : cap the computed delay

Example with max_retries=3, base=2:
    attempt 1 fail → wait ~2s  → attempt 2
    attempt 2 fail → wait ~4s  → attempt 3
    attempt 3 fail → wait ~8s  → attempt 4 (last)
    attempt 4 fail → DEAD_LETTER
"""

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 3
    backoff_base: float = 2.0
    backoff_multiplier: float = 2.0
    jitter: float = 0.2          # ±20%
    max_backoff: float = 300.0   # 5 minutes cap

    def should_retry(self, attempt: int) -> bool:
        """attempt is 1-based. Returns True if we should schedule another attempt."""
        return attempt <= self.max_retries

    def backoff_seconds(self, attempt: int) -> float:
        """
        Compute seconds to wait before attempt `attempt+1`.
        attempt is 1-based (the attempt that just failed).
        """
        raw = self.backoff_base * (self.backoff_multiplier ** (attempt - 1))
        capped = min(raw, self.max_backoff)
        jitter_range = capped * self.jitter
        return capped + random.uniform(-jitter_range, jitter_range)


DEFAULT_RETRY_POLICY = RetryPolicy()
