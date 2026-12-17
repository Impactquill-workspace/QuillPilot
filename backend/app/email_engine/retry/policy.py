"""Retry classification and bounded exponential backoff with jitter."""

import random


def compute_backoff_seconds(
    attempt: int,
    base_seconds: int = 30,
    max_seconds: int = 1800,
) -> int:
    """Compute bounded exponential backoff with small random jitter."""
    exponent = max(attempt - 1, 0)
    raw_delay = min(base_seconds * (2**exponent), max_seconds)
    jitter = random.randint(0, max(1, min(30, raw_delay // 4)))
    return int(raw_delay + jitter)


def classify_failure(error_code: str | None, retryable: bool) -> str:
    """Map provider failure to next job state ('ambiguous', 'retry_scheduled', or 'failed')."""
    if error_code == "timeout":
        # Ambiguous timeout after send must NOT blind-retry to avoid duplicate sends.
        return "ambiguous"
    if error_code == "403":
        return "failed"
    if retryable or error_code == "429":
        return "retry_scheduled"
    if error_code and error_code.isdigit() and int(error_code) >= 500:
        return "retry_scheduled"
    return "failed"
