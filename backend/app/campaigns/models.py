"""SQLAlchemy models for campaigns, per-recipient state, email jobs, and audit logs."""

from datetime import datetime
import uuid

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class Campaign(Base, TimestampMixin):
    """Email campaign definition and execution configuration."""

    __tablename__ = "campaigns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    google_account_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("google_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    provider_type: Mapped[str] = mapped_column(String(32), default="gmail", nullable=False)
    sending_profile_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("sending_profiles.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    contact_list_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("contact_lists.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    template_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("email_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    subject_template: Mapped[str] = mapped_column(Text, nullable=False)
    html_body_template: Mapped[str] = mapped_column(Text, nullable=False)
    text_body_template: Mapped[str | None] = mapped_column(Text, nullable=True)

    # draft | scheduled | running | paused | completed | cancelled
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True, nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    daily_limit: Mapped[int] = mapped_column(Integer, default=200, nullable=False)
    delay_min_seconds: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    delay_max_seconds: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    # send | drafts
    action_mode: Mapped[str] = mapped_column(String(16), default="send", nullable=False)
    track_opens: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    track_clicks: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reply_to: Mapped[str | None] = mapped_column(String(320), nullable=True)
    preview_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    send_as_replies: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verify_emails: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    advanced_settings: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    recipients: Mapped[list["CampaignRecipient"]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
    )
    jobs: Mapped[list["EmailJob"]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
    )
    followup_sequences = relationship(
        "FollowupSequence",
        back_populates="campaign",
        cascade="all, delete-orphan",
        order_by="FollowupSequence.step_number",
    )


class CampaignRecipient(Base, TimestampMixin):
    """Personalized recipient snapshot and delivery state for a campaign."""

    __tablename__ = "campaign_recipients"
    __table_args__ = (
        UniqueConstraint("campaign_id", "contact_id", name="uq_campaign_recipient_contact"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    campaign_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    contact_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("contacts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    rendered_subject: Mapped[str] = mapped_column(Text, nullable=False)
    rendered_html: Mapped[str] = mapped_column(Text, nullable=False)
    rendered_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    # pending | queued | sending | sent | failed | cancelled | ambiguous
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True, nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    thread_id: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bounced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    open_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    click_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    campaign: Mapped["Campaign"] = relationship(back_populates="recipients")
    email_jobs: Mapped[list["EmailJob"]] = relationship(
        back_populates="recipient",
        cascade="all, delete-orphan",
        order_by="EmailJob.step_number",
    )

    @property
    def email_job(self) -> "EmailJob | None":
        """Return initial (step 0) email job for backward compatibility."""
        for job in self.email_jobs:
            if job.step_number == 0:
                return job
        return self.email_jobs[0] if self.email_jobs else None


class EmailJob(Base, TimestampMixin):
    """Idempotent unit of dispatch work for one CampaignRecipient step."""

    __tablename__ = "email_jobs"
    __table_args__ = (
        UniqueConstraint("campaign_recipient_id", "step_number", name="uq_email_jobs_recipient_step"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    campaign_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    campaign_recipient_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("campaign_recipients.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    google_account_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("google_accounts.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    provider_type: Mapped[str] = mapped_column(String(32), default="gmail", nullable=False)
    sending_profile_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("sending_profiles.id", ondelete="RESTRICT"),
        index=True,
        nullable=True,
    )
    step_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    followup_sequence_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("followup_sequences.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)

    # queued | in_progress | succeeded | retry_scheduled | failed | cancelled | ambiguous
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    campaign: Mapped["Campaign"] = relationship(back_populates="jobs")
    recipient: Mapped["CampaignRecipient"] = relationship(back_populates="email_jobs")


class AuditLog(Base, TimestampMixin):
    """Immutable audit trail for user and engine campaign actions."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
