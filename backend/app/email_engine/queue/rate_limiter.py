"""Per-account and per-provider daily cap and inter-send spacing rate limiter."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging

import redis
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.campaigns.models import EmailJob
from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of checking whether a sender identity may send right now."""

    allowed: bool
    retry_after_seconds: int = 0
    reason: str | None = None


class AccountRateLimiter:
    """Enforces daily send caps and minimum spacing between sends per account/profile."""

    def __init__(self, redis_url: str | None = None) -> None:
        settings = get_settings()
        self._redis_url = redis_url or settings.redis_url

    def check_and_reserve(
        self,
        db: Session,
        google_account_id: str | None = None,
        daily_limit: int = 200,
        min_spacing_seconds: int = 5,
        sending_profile_id: str | None = None,
    ) -> RateLimitDecision:
        """Verify daily quota and send spacing; reserve spacing slot if allowed."""
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(hours=24)

        query = db.query(func.count(EmailJob.id)).filter(
            EmailJob.status == "succeeded",
            EmailJob.updated_at >= window_start,
        )
        if sending_profile_id:
            query = query.filter(EmailJob.sending_profile_id == sending_profile_id)
            limiter_key = f"profile:{sending_profile_id}"
        else:
            query = query.filter(EmailJob.google_account_id == google_account_id)
            limiter_key = f"gmail:{google_account_id}"

        sent_last_24h = query.scalar() or 0
        if int(sent_last_24h) >= daily_limit:
            return RateLimitDecision(
                allowed=False,
                retry_after_seconds=3600,
                reason=f"Daily send limit ({daily_limit}) reached for this sending provider.",
            )

        if min_spacing_seconds <= 0:
            return RateLimitDecision(allowed=True)

        redis_decision = self._try_redis_spacing(limiter_key, min_spacing_seconds)
        if redis_decision is not None:
            return redis_decision

        last_query = db.query(func.max(EmailJob.updated_at)).filter(
            EmailJob.status == "succeeded"
        )
        if sending_profile_id:
            last_query = last_query.filter(EmailJob.sending_profile_id == sending_profile_id)
        else:
            last_query = last_query.filter(EmailJob.google_account_id == google_account_id)

        last_sent_at = last_query.scalar()
        if last_sent_at is not None:
            if last_sent_at.tzinfo is None:
                last_sent_at = last_sent_at.replace(tzinfo=timezone.utc)
            elapsed = (now - last_sent_at).total_seconds()
            if elapsed < min_spacing_seconds:
                wait_seconds = max(1, int(min_spacing_seconds - elapsed) + 1)
                return RateLimitDecision(
                    allowed=False,
                    retry_after_seconds=wait_seconds,
                    reason="Account send spacing active.",
                )

        return RateLimitDecision(allowed=True)

    def _try_redis_spacing(
        self, limiter_key: str, min_spacing_seconds: int
    ) -> RateLimitDecision | None:
        key = f"quillpilot:rate:{limiter_key}"
        try:
            client = redis.Redis.from_url(
                self._redis_url,
                socket_connect_timeout=0.3,
                socket_timeout=0.3,
            )
            acquired = client.set(key, "1", nx=True, ex=min_spacing_seconds)
            if acquired:
                return RateLimitDecision(allowed=True)
            ttl = client.ttl(key)
            retry_after = max(
                1, int(ttl) if isinstance(ttl, int) and ttl > 0 else min_spacing_seconds
            )
            return RateLimitDecision(
                allowed=False,
                retry_after_seconds=retry_after,
                reason="Account send spacing active (Redis).",
            )
        except Exception as exc:
            logger.debug("Redis unavailable for rate limiter, falling back to DB: %s", exc)
            return None
