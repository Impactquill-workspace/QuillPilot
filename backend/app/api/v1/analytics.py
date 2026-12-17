"""Campaign analytics reports, suppression management, and mailbox sync triggers."""

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
import httpx
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.analytics.models import EmailEvent, SuppressionEntry
from app.auth.dependencies import get_current_user
from app.auth.models import GoogleAccount, User
from app.auth.service import GMAIL_READONLY_SCOPE
from app.campaigns.models import Campaign, CampaignRecipient
from app.campaigns.schemas import CampaignStats
from app.campaigns.service import CampaignDomainError, compute_campaign_stats, get_owned_campaign
from app.core.config import get_settings, update_public_base_url_env
from app.database.session import get_db
from app.email_engine.mailbox_sync import (
    MailboxSyncError,
    register_gmail_watch,
    sync_mailbox_history,
)
from app.email_engine.tracking.service import add_to_suppression_list

router = APIRouter(prefix="/analytics", tags=["analytics"])

TRACKING_DISCLAIMER = (
    "Open and click metrics are estimates only: image proxies, privacy protections, "
    "and link-scanning security tools can affect counts. Provider acceptance does not "
    "guarantee inbox placement."
)


class OverviewResponse(BaseModel):
    """High-level outreach metrics across all campaigns owned by the user."""

    total_campaigns: int
    total_sent: int
    total_replies: int
    total_bounces: int
    total_unsubscribes: int
    estimated_opens: int
    estimated_clicks: int
    suppressed_count: int
    public_base_url: str
    is_local_tracking_url: bool
    tracking_disclaimer: str = TRACKING_DISCLAIMER


class EmailEventSummary(BaseModel):
    """Auditable email event record."""

    id: str
    campaign_id: str | None = None
    campaign_recipient_id: str | None = None
    email: str
    event_type: str
    provider_message_id: str | None = None
    thread_id: str | None = None
    event_metadata: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime


class CampaignReportResponse(BaseModel):
    """Detailed campaign performance report with audit events."""

    campaign_id: str
    campaign_name: str
    status: str
    stats: CampaignStats
    estimated_unique_opens: int
    estimated_total_opens: int
    estimated_unique_clicks: int
    estimated_total_clicks: int
    replies: int
    bounces: int
    unsubscribes: int
    tracking_disclaimer: str = TRACKING_DISCLAIMER
    recent_events: list[EmailEventSummary] = Field(default_factory=list)


class SuppressionEntrySummary(BaseModel):
    """Suppressed email record."""

    id: str
    email: str
    reason: str
    source: str
    created_at: datetime


class AddSuppressionRequest(BaseModel):
    """Manually suppress an email address."""

    email: EmailStr
    reason: str = Field(default="manual", pattern="^(manual|unsubscribe|bounce)$")


class MailboxSyncRequest(BaseModel):
    """Request to sync a connected Google account's mailbox history."""

    google_account_id: str | None = None


class MailboxSyncResponse(BaseModel):
    """Result of syncing Gmail history for replies and bounces."""

    email: str
    messages_inspected: int
    replies_matched: int
    bounces_matched: int
    followups_cancelled: int
    last_history_id: str | None = None


class WatchRegisterResponse(BaseModel):
    """Result of registering Gmail Pub/Sub watch."""

    email: str
    history_id: str
    expiration: datetime | None = None


@router.get("/overview", response_model=OverviewResponse)
def get_analytics_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OverviewResponse:
    """Return aggregate analytics across all campaigns for the user."""
    total_campaigns = (
        db.query(func.count(Campaign.id))
        .filter(Campaign.user_id == current_user.id)
        .scalar()
        or 0
    )
    event_rows = (
        db.query(EmailEvent.event_type, func.count(EmailEvent.id))
        .filter(EmailEvent.user_id == current_user.id)
        .group_by(EmailEvent.event_type)
        .all()
    )
    counts = {ev_type: int(cnt) for ev_type, cnt in event_rows}
    suppressed_count = (
        db.query(func.count(SuppressionEntry.id))
        .filter(SuppressionEntry.user_id == current_user.id)
        .scalar()
        or 0
    )

    base_url = get_settings().public_base_url.rstrip("/")
    lowered_base = base_url.lower()
    is_local_tracking = "localhost" in lowered_base or "127.0.0.1" in lowered_base

    return OverviewResponse(
        total_campaigns=int(total_campaigns),
        total_sent=counts.get("sent", 0),
        total_replies=counts.get("reply", 0),
        total_bounces=counts.get("bounce", 0),
        total_unsubscribes=counts.get("unsubscribe", 0),
        estimated_opens=counts.get("open", 0),
        estimated_clicks=counts.get("click", 0),
        suppressed_count=int(suppressed_count),
        public_base_url=base_url,
        is_local_tracking_url=is_local_tracking,
    )


@router.get("/campaigns/{campaign_id}", response_model=CampaignReportResponse)
def get_campaign_report(
    campaign_id: str,
    event_limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CampaignReportResponse:
    """Return campaign report with estimated engagement, replies, bounces, and events."""
    try:
        campaign = get_owned_campaign(db, current_user.id, campaign_id)
    except CampaignDomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    stats = compute_campaign_stats(db, campaign.id)
    recipients = (
        db.query(CampaignRecipient)
        .filter(CampaignRecipient.campaign_id == campaign.id)
        .all()
    )

    unique_opens = sum(1 for r in recipients if r.open_count > 0)
    total_opens = sum(r.open_count for r in recipients)
    unique_clicks = sum(1 for r in recipients if r.click_count > 0)
    total_clicks = sum(r.click_count for r in recipients)
    replies = sum(1 for r in recipients if r.replied_at is not None)
    bounces = sum(1 for r in recipients if r.bounced_at is not None)
    unsubscribes = sum(1 for r in recipients if r.unsubscribed_at is not None)

    events = (
        db.query(EmailEvent)
        .filter(EmailEvent.campaign_id == campaign.id)
        .order_by(EmailEvent.occurred_at.desc())
        .limit(event_limit)
        .all()
    )

    return CampaignReportResponse(
        campaign_id=campaign.id,
        campaign_name=campaign.name,
        status=campaign.status,
        stats=stats,
        estimated_unique_opens=unique_opens,
        estimated_total_opens=total_opens,
        estimated_unique_clicks=unique_clicks,
        estimated_total_clicks=total_clicks,
        replies=replies,
        bounces=bounces,
        unsubscribes=unsubscribes,
        recent_events=[
            EmailEventSummary(
                id=ev.id,
                campaign_id=ev.campaign_id,
                campaign_recipient_id=ev.campaign_recipient_id,
                email=ev.email,
                event_type=ev.event_type,
                provider_message_id=ev.provider_message_id,
                thread_id=ev.thread_id,
                event_metadata=ev.event_metadata or {},
                occurred_at=ev.occurred_at,
            )
            for ev in events
        ],
    )


@router.get("/suppression", response_model=list[SuppressionEntrySummary])
def list_suppression(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SuppressionEntrySummary]:
    """List suppressed email addresses for the user."""
    entries = (
        db.query(SuppressionEntry)
        .filter(SuppressionEntry.user_id == current_user.id)
        .order_by(SuppressionEntry.created_at.desc())
        .all()
    )
    return [
        SuppressionEntrySummary(
            id=item.id,
            email=item.email,
            reason=item.reason,
            source=item.source,
            created_at=item.created_at,
        )
        for item in entries
    ]


@router.post(
    "/suppression",
    response_model=SuppressionEntrySummary,
    status_code=status.HTTP_201_CREATED,
)
def add_suppression(
    payload: AddSuppressionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SuppressionEntrySummary:
    """Add an email address to the suppression list."""
    entry = add_to_suppression_list(
        db=db,
        user_id=current_user.id,
        email=str(payload.email),
        reason=payload.reason,
        source="manual_api",
    )
    db.commit()
    db.refresh(entry)
    return SuppressionEntrySummary(
        id=entry.id,
        email=entry.email,
        reason=entry.reason,
        source=entry.source,
        created_at=entry.created_at,
    )


@router.delete("/suppression/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_suppression(
    entry_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Remove an email from the suppression list."""
    entry = (
        db.query(SuppressionEntry)
        .filter(
            SuppressionEntry.id == entry_id,
            SuppressionEntry.user_id == current_user.id,
        )
        .first()
    )
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Suppression entry not found.",
        )
    db.delete(entry)
    db.commit()


def _resolve_connected_accounts(
    db: Session, user_id: str, google_account_id: str | None
) -> list[GoogleAccount]:
    query = (
        db.query(GoogleAccount)
        .filter(
            GoogleAccount.user_id == user_id,
            GoogleAccount.is_connected.is_(True),
        )
        .order_by(GoogleAccount.created_at.asc())
    )
    if google_account_id:
        query = query.filter(GoogleAccount.id == google_account_id)
    accounts = query.all()
    if not accounts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No connected Google account found.",
        )
    return accounts


def _resolve_connected_account(
    db: Session, user_id: str, google_account_id: str | None
) -> GoogleAccount:
    return _resolve_connected_accounts(db, user_id, google_account_id)[0]


@router.post("/sync-mailbox", response_model=MailboxSyncResponse)
def trigger_mailbox_sync(
    payload: MailboxSyncRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MailboxSyncResponse:
    """Manually synchronize Gmail mailbox history for replies and bounces."""
    requested_id = payload.google_account_id if payload else None
    accounts = _resolve_connected_accounts(db, current_user.id, requested_id)

    # When syncing all accounts, prefer those with gmail.readonly (fallback to all if none have it).
    if not requested_id:
        readable = [
            acc
            for acc in accounts
            if acc.oauth_token and GMAIL_READONLY_SCOPE in acc.oauth_token.scopes.split(" ")
        ]
        if readable:
            accounts = readable

    synced_emails: list[str] = []
    messages_inspected = 0
    replies_matched = 0
    bounces_matched = 0
    followups_cancelled = 0
    last_history_id: str | None = None
    last_error: MailboxSyncError | None = None

    for account in accounts:
        try:
            summary = sync_mailbox_history(db=db, account=account)
        except MailboxSyncError as exc:
            last_error = exc
            if len(accounts) == 1:
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
            continue
        synced_emails.append(account.email)
        messages_inspected += summary.messages_inspected
        replies_matched += summary.replies_matched
        bounces_matched += summary.bounces_matched
        followups_cancelled += summary.followups_cancelled
        if summary.last_history_id:
            last_history_id = summary.last_history_id

    if not synced_emails and last_error is not None:
        raise HTTPException(status_code=last_error.status_code, detail=str(last_error)) from last_error

    return MailboxSyncResponse(
        email=", ".join(synced_emails) if synced_emails else accounts[0].email,
        messages_inspected=messages_inspected,
        replies_matched=replies_matched,
        bounces_matched=bounces_matched,
        followups_cancelled=followups_cancelled,
        last_history_id=last_history_id,
    )


@router.post("/watch", response_model=WatchRegisterResponse)
def register_mailbox_watch(
    payload: MailboxSyncRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WatchRegisterResponse:
    """Register or renew Gmail Pub/Sub watch for mailbox notifications."""
    account = _resolve_connected_account(
        db, current_user.id, payload.google_account_id if payload else None
    )
    try:
        history_id, expiration = register_gmail_watch(db=db, account=account)
    except MailboxSyncError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return WatchRegisterResponse(
        email=account.email,
        history_id=history_id,
        expiration=expiration,
    )


class TrackingUrlRequest(BaseModel):
    """Verify or update the active public tracking URL (tunnel or custom domain)."""

    public_base_url: str | None = Field(default=None, max_length=500)


class TrackingUrlStatusResponse(BaseModel):
    """Live reachability status for the public tracking base URL."""

    public_base_url: str
    is_local_tracking_url: bool
    reachable: bool
    status_code: int | None = None
    error_detail: str | None = None


@router.post("/tracking-url", response_model=TrackingUrlStatusResponse)
def configure_or_check_tracking_url(
    payload: TrackingUrlRequest | None = None,
    current_user: User = Depends(get_current_user),
) -> TrackingUrlStatusResponse:
    """Save (if provided) and probe PUBLIC_BASE_URL/api/v1/health for live Gmail tracking."""
    _ = current_user
    settings = get_settings()
    target_url = (
        payload.public_base_url.strip().rstrip("/")
        if payload and payload.public_base_url and payload.public_base_url.strip()
        else settings.public_base_url.rstrip("/")
    )
    parsed = urlparse(target_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Tracking URL must be a valid http:// or https:// URL.",
        )

    if payload and payload.public_base_url and payload.public_base_url.strip():
        settings = update_public_base_url_env(target_url)

    prefix = settings.api_v1_prefix.rstrip("/")
    probe_url = f"{target_url}{prefix}/health"
    reachable = False
    status_code: int | None = None
    error_detail: str | None = None
    try:
        resp = httpx.get(probe_url, timeout=6.0, follow_redirects=True)
        status_code = resp.status_code
        reachable = 200 <= resp.status_code < 300
        if not reachable:
            error_detail = f"Health probe returned HTTP {resp.status_code}"
    except Exception as exc:
        error_detail = str(exc)

    lowered = target_url.lower()
    is_local = "localhost" in lowered or "127.0.0.1" in lowered
    return TrackingUrlStatusResponse(
        public_base_url=target_url,
        is_local_tracking_url=is_local,
        reachable=reachable,
        status_code=status_code,
        error_detail=error_detail,
    )
