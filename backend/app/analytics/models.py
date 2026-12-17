"""SQLAlchemy models for suppression list and normalized email activity events."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import DateTime, ForeignKey, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class SuppressionEntry(Base, TimestampMixin):
    """Per-user suppressed email address (unsubscribed, bounced, or manual)."""

    __tablename__ = "suppression_list"
    __table_args__ = (
        UniqueConstraint("user_id", "email", name="uq_suppression_user_email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    # unsubscribe | bounce | manual
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(128), default="system", nullable=False)


class EmailEvent(Base, TimestampMixin):
    """Normalized auditable event for send, open, click, reply, bounce, and unsubscribe."""

    __tablename__ = "email_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    campaign_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    campaign_recipient_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("campaign_recipients.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    # sent | open | click | reply | bounce | unsubscribe | suppressed
    event_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    thread_id: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    event_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
        nullable=False,
    )
