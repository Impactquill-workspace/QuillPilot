"""Pydantic schemas for Campaign creation, follow-ups, lifecycle actions, and job visibility."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class FollowupStepInput(BaseModel):
    """Configuration for a single automated follow-up step."""

    step_number: int = Field(ge=1, le=10)
    delay_hours: int = Field(default=48, ge=0, le=24 * 60)
    subject_template: str | None = Field(default=None, max_length=998)
    html_body_template: str = Field(min_length=1)
    text_body_template: str | None = None
    stop_on_reply: bool = True
    stop_on_bounce: bool = True
    stop_on_unsubscribe: bool = True
    stop_on_open: bool = False
    stop_on_click: bool = False
    send_to_everyone: bool = False
    new_thread: bool = False


class FollowupSequenceSummary(BaseModel):
    """Serialized follow-up step attached to a campaign."""

    id: str
    step_number: int
    delay_hours: int
    subject_template: str | None = None
    html_body_template: str
    text_body_template: str | None = None
    stop_on_reply: bool
    stop_on_bounce: bool
    stop_on_unsubscribe: bool
    stop_on_open: bool = False
    stop_on_click: bool = False
    send_to_everyone: bool = False
    new_thread: bool = False


class CampaignCreateRequest(BaseModel):
    """Create a campaign targeting a contact list from a connected Google account."""

    name: str = Field(min_length=1, max_length=255)
    provider_type: Literal["gmail", "smtp", "ses"] = "gmail"
    google_account_id: str | None = None
    sending_profile_id: str | None = None
    contact_list_id: str
    template_id: str | None = None
    subject_template: str | None = Field(default=None, max_length=998)
    html_body_template: str | None = None
    text_body_template: str | None = None
    scheduled_at: datetime | None = None
    start_now: bool = False
    daily_limit: int = Field(default=200, ge=1, le=2000)
    delay_min_seconds: int = Field(default=5, ge=0, le=86400)
    delay_max_seconds: int = Field(default=15, ge=0, le=86400)
    max_retries: int = Field(default=3, ge=0, le=10)
    action_mode: Literal["send", "drafts"] = "send"
    track_opens: bool = True
    track_clicks: bool = True
    reply_to: str | None = Field(default=None, max_length=320)
    preview_text: str | None = Field(default=None, max_length=500)
    send_as_replies: bool = False
    verify_emails: bool = False
    advanced_settings: dict[str, Any] = Field(default_factory=dict)
    followups: list[FollowupStepInput] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_delays(self) -> "CampaignCreateRequest":
        if self.delay_max_seconds < self.delay_min_seconds:
            raise ValueError("delay_max_seconds must be >= delay_min_seconds.")
        if self.action_mode == "drafts" and self.provider_type != "gmail":
            raise ValueError("Create Drafts mode is only supported for Gmail API campaigns.")
        seen_steps: set[int] = set()
        for step in self.followups:
            if step.step_number in seen_steps:
                raise ValueError(f"Duplicate follow-up step_number: {step.step_number}")
            seen_steps.add(step.step_number)
        return self


class CampaignStats(BaseModel):
    """Recipient-level progress and engagement counts for a campaign."""

    total_recipients: int = 0
    pending: int = 0
    queued: int = 0
    sending: int = 0
    sent: int = 0
    draft_created: int = 0
    failed: int = 0
    cancelled: int = 0
    ambiguous: int = 0
    unique_opens: int = 0
    total_opens: int = 0
    unique_clicks: int = 0
    total_clicks: int = 0
    replies: int = 0
    bounces: int = 0
    unsubscribes: int = 0


class CampaignSummary(BaseModel):
    """High-level campaign summary with recipient stats."""

    id: str
    name: str
    status: str
    provider_type: str = "gmail"
    action_mode: str = "send"
    track_opens: bool = True
    track_clicks: bool = True
    reply_to: str | None = None
    preview_text: str | None = None
    send_as_replies: bool = False
    verify_emails: bool = False
    advanced_settings: dict[str, Any] = Field(default_factory=dict)
    subject_template: str = ""
    html_body_template: str = ""
    google_account_id: str | None = None
    sending_profile_id: str | None = None
    contact_list_id: str
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    daily_limit: int
    delay_min_seconds: int
    delay_max_seconds: int
    max_retries: int
    created_at: datetime
    stats: CampaignStats


class EmailJobDetail(BaseModel):
    """Per-recipient queue job execution status."""

    id: str
    step_number: int = 0
    idempotency_key: str
    status: str
    attempt_count: int
    max_attempts: int
    next_attempt_at: datetime | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None


class CampaignRecipientDetail(BaseModel):
    """Per-recipient status and latest job info."""

    id: str
    email: str
    rendered_subject: str
    status: str
    provider_message_id: str | None = None
    thread_id: str | None = None
    last_error: str | None = None
    sent_at: datetime | None = None
    replied_at: datetime | None = None
    bounced_at: datetime | None = None
    unsubscribed_at: datetime | None = None
    open_count: int = 0
    click_count: int = 0
    job: EmailJobDetail | None = None
    jobs: list[EmailJobDetail] = Field(default_factory=list)


class CampaignDetailResponse(BaseModel):
    """Full campaign details including recipient/job statuses and follow-up sequence."""

    campaign: CampaignSummary
    recipients: list[CampaignRecipientDetail]
    followups: list[FollowupSequenceSummary] = Field(default_factory=list)


class RetryFailedRequest(BaseModel):
    """Options when retrying failed campaign jobs."""

    include_ambiguous: bool = False


class CampaignActionResponse(BaseModel):
    """Response after start, pause, resume, cancel, or retry-failed."""

    campaign: CampaignSummary
    affected_jobs: int = 0
    message: str
