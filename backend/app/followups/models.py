"""SQLAlchemy models for automated campaign follow-up sequences."""

import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class FollowupSequence(Base, TimestampMixin):
    """Scheduled follow-up step attached to a campaign."""

    __tablename__ = "followup_sequences"
    __table_args__ = (
        UniqueConstraint("campaign_id", "step_number", name="uq_followup_campaign_step"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    campaign_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    delay_hours: Mapped[int] = mapped_column(Integer, default=48, nullable=False)
    subject_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    html_body_template: Mapped[str] = mapped_column(Text, nullable=False)
    text_body_template: Mapped[str | None] = mapped_column(Text, nullable=True)

    stop_on_reply: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stop_on_bounce: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stop_on_unsubscribe: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stop_on_open: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    stop_on_click: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    send_to_everyone: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    new_thread: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    campaign = relationship("Campaign", back_populates="followup_sequences")
