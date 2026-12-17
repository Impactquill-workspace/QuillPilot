"""Campaign orchestration, follow-ups, suppression checks, and idempotent job execution."""

from datetime import datetime, timedelta, timezone
import html
import json
import logging
import random
import socket
from typing import Callable

import dns.exception
import dns.resolver

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.analytics.models import EmailEvent
from app.auth.models import GoogleAccount, User
from app.auth.service import GoogleOAuthService, OAuthConfigurationError, OAuthFlowError
from app.campaigns.models import AuditLog, Campaign, CampaignRecipient, EmailJob
from app.campaigns.schemas import (
    CampaignCreateRequest,
    CampaignDetailResponse,
    CampaignRecipientDetail,
    CampaignStats,
    CampaignSummary,
    EmailJobDetail,
    FollowupSequenceSummary,
    FollowupStepInput,
)
from app.contacts.models import Contact, ContactList
from app.core.security import TokenCipher
from app.email_engine.providers.base import EmailPayload, EmailProviderAdapter
from app.email_engine.providers.gmail import GmailProviderAdapter
from app.email_engine.providers.models import SendingProfile
from app.email_engine.providers.ses import SESProviderAdapter
from app.email_engine.providers.smtp import SMTPProviderAdapter
from app.email_engine.queue.rate_limiter import AccountRateLimiter
from app.email_engine.retry.policy import classify_failure, compute_backoff_seconds
from app.email_engine.tracking.service import (
    add_to_suppression_list,
    apply_tracking_and_unsubscribe,
    cancel_pending_followups_for_recipient,
    is_suppressed,
    record_email_event,
)
from app.followups.models import FollowupSequence
from app.templates.models import EmailTemplate
from app.templates.renderer import TemplateRenderError, render_for_contact, validate_template_syntax

logger = logging.getLogger(__name__)


class CampaignDomainError(RuntimeError):
    """Domain validation or state transition error for campaigns."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def record_audit_log(
    db: Session,
    user_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict | None = None,
) -> None:
    """Persist an audit log record in the current transaction."""
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details=details or {},
        )
    )


def compute_campaign_stats(db: Session, campaign_id: str) -> CampaignStats:
    """Aggregate recipient statuses and engagement counts for a campaign."""
    rows = (
        db.query(
            CampaignRecipient.status,
            CampaignRecipient.open_count,
            CampaignRecipient.click_count,
            CampaignRecipient.replied_at,
            CampaignRecipient.bounced_at,
            CampaignRecipient.unsubscribed_at,
        )
        .filter(CampaignRecipient.campaign_id == campaign_id)
        .all()
    )
    counts: dict[str, int] = {}
    unique_opens = 0
    total_opens = 0
    unique_clicks = 0
    total_clicks = 0
    replies = 0
    bounces = 0
    unsubscribes = 0

    for status_name, open_cnt, click_cnt, replied_at, bounced_at, unsub_at in rows:
        counts[status_name] = counts.get(status_name, 0) + 1
        if open_cnt > 0:
            unique_opens += 1
        total_opens += int(open_cnt or 0)
        if click_cnt > 0:
            unique_clicks += 1
        total_clicks += int(click_cnt or 0)
        if replied_at is not None:
            replies += 1
        if bounced_at is not None:
            bounces += 1
        if unsub_at is not None:
            unsubscribes += 1

    total = len(rows)
    return CampaignStats(
        total_recipients=total,
        pending=counts.get("pending", 0),
        queued=counts.get("queued", 0),
        sending=counts.get("sending", 0),
        sent=counts.get("sent", 0),
        draft_created=counts.get("draft_created", 0),
        failed=counts.get("failed", 0),
        cancelled=counts.get("cancelled", 0),
        ambiguous=counts.get("ambiguous", 0),
        unique_opens=unique_opens,
        total_opens=total_opens,
        unique_clicks=unique_clicks,
        total_clicks=total_clicks,
        replies=replies,
        bounces=bounces,
        unsubscribes=unsubscribes,
    )


def serialize_campaign(db: Session, campaign: Campaign) -> CampaignSummary:
    """Serialize Campaign ORM model with live recipient counts."""
    return CampaignSummary(
        id=campaign.id,
        name=campaign.name,
        status=campaign.status,
        provider_type=campaign.provider_type,
        action_mode=campaign.action_mode,
        track_opens=campaign.track_opens,
        track_clicks=campaign.track_clicks,
        reply_to=campaign.reply_to,
        preview_text=campaign.preview_text,
        send_as_replies=campaign.send_as_replies,
        verify_emails=campaign.verify_emails,
        advanced_settings=campaign.advanced_settings or {},
        subject_template=campaign.subject_template,
        html_body_template=campaign.html_body_template,
        google_account_id=campaign.google_account_id,
        sending_profile_id=campaign.sending_profile_id,
        contact_list_id=campaign.contact_list_id,
        scheduled_at=campaign.scheduled_at,
        started_at=campaign.started_at,
        completed_at=campaign.completed_at,
        daily_limit=campaign.daily_limit,
        delay_min_seconds=campaign.delay_min_seconds,
        delay_max_seconds=campaign.delay_max_seconds,
        max_retries=campaign.max_retries,
        created_at=campaign.created_at,
        stats=compute_campaign_stats(db, campaign.id),
    )


def serialize_followup(seq: FollowupSequence) -> FollowupSequenceSummary:
    """Serialize FollowupSequence ORM model."""
    return FollowupSequenceSummary(
        id=seq.id,
        step_number=seq.step_number,
        delay_hours=seq.delay_hours,
        subject_template=seq.subject_template,
        html_body_template=seq.html_body_template,
        text_body_template=seq.text_body_template,
        stop_on_reply=seq.stop_on_reply,
        stop_on_bounce=seq.stop_on_bounce,
        stop_on_unsubscribe=seq.stop_on_unsubscribe,
        stop_on_open=seq.stop_on_open,
        stop_on_click=seq.stop_on_click,
        send_to_everyone=seq.send_to_everyone,
        new_thread=seq.new_thread,
    )


def get_owned_campaign(db: Session, user_id: str, campaign_id: str) -> Campaign:
    """Fetch a campaign verifying user ownership."""
    campaign = (
        db.query(Campaign)
        .filter(Campaign.id == campaign_id, Campaign.user_id == user_id)
        .first()
    )
    if not campaign:
        raise CampaignDomainError("Campaign not found.", status_code=404)
    return campaign


def get_campaign_detail(db: Session, user: User, campaign_id: str) -> CampaignDetailResponse:
    """Return full campaign summary plus recipient, job, and follow-up details."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    recipients = (
        db.query(CampaignRecipient)
        .filter(CampaignRecipient.campaign_id == campaign.id)
        .order_by(CampaignRecipient.created_at.asc())
        .all()
    )
    recipient_items: list[CampaignRecipientDetail] = []
    for rec in recipients:
        job_details = [
            EmailJobDetail(
                id=job.id,
                step_number=job.step_number,
                idempotency_key=job.idempotency_key,
                status=job.status,
                attempt_count=job.attempt_count,
                max_attempts=job.max_attempts,
                next_attempt_at=job.next_attempt_at,
                last_error_code=job.last_error_code,
                last_error_message=job.last_error_message,
            )
            for job in rec.email_jobs
        ]
        primary_job = job_details[0] if job_details else None
        recipient_items.append(
            CampaignRecipientDetail(
                id=rec.id,
                email=rec.email,
                rendered_subject=rec.rendered_subject,
                status=rec.status,
                provider_message_id=rec.provider_message_id,
                thread_id=rec.thread_id,
                last_error=rec.last_error,
                sent_at=rec.sent_at,
                replied_at=rec.replied_at,
                bounced_at=rec.bounced_at,
                unsubscribed_at=rec.unsubscribed_at,
                open_count=rec.open_count,
                click_count=rec.click_count,
                job=primary_job,
                jobs=job_details,
            )
        )

    return CampaignDetailResponse(
        campaign=serialize_campaign(db, campaign),
        recipients=recipient_items,
        followups=[serialize_followup(seq) for seq in campaign.followup_sequences],
    )


def create_campaign(db: Session, user: User, payload: CampaignCreateRequest) -> Campaign:
    """Create a campaign, render per-recipient messages, and create idempotent email jobs."""
    account: GoogleAccount | None = None
    sending_profile: SendingProfile | None = None

    if payload.provider_type == "gmail":
        acc_query = (
            db.query(GoogleAccount)
            .filter(
                GoogleAccount.user_id == user.id,
                GoogleAccount.is_connected.is_(True),
            )
            .order_by(GoogleAccount.created_at.asc())
        )
        if payload.google_account_id:
            acc_query = acc_query.filter(GoogleAccount.id == payload.google_account_id)
        account = acc_query.first()
        if not account:
            raise CampaignDomainError(
                "No connected Google account found for this campaign.", status_code=400
            )
    else:
        prof_query = db.query(SendingProfile).filter(
            SendingProfile.user_id == user.id,
            SendingProfile.provider_type == payload.provider_type,
            SendingProfile.is_active.is_(True),
        )
        if payload.sending_profile_id:
            prof_query = prof_query.filter(SendingProfile.id == payload.sending_profile_id)
        sending_profile = prof_query.first()
        if not sending_profile:
            raise CampaignDomainError(
                f"No active '{payload.provider_type}' sending profile found.", status_code=400
            )

    contact_list = (
        db.query(ContactList)
        .filter(ContactList.id == payload.contact_list_id, ContactList.user_id == user.id)
        .first()
    )
    if not contact_list:
        raise CampaignDomainError("Contact list not found.", status_code=404)

    contacts = (
        db.query(Contact)
        .filter(Contact.contact_list_id == contact_list.id, Contact.validation_status == "valid")
        .order_by(Contact.created_at.asc())
        .all()
    )
    if not contacts:
        raise CampaignDomainError("Contact list has no valid contacts.", status_code=422)

    subject_tpl = payload.subject_template
    html_tpl = payload.html_body_template
    text_tpl = payload.text_body_template

    if payload.template_id:
        saved = (
            db.query(EmailTemplate)
            .filter(EmailTemplate.id == payload.template_id, EmailTemplate.user_id == user.id)
            .first()
        )
        if not saved:
            raise CampaignDomainError("Email template not found.", status_code=404)
        subject_tpl = subject_tpl or saved.subject_template
        html_tpl = html_tpl or saved.html_body_template
        text_tpl = text_tpl if text_tpl is not None else saved.text_body_template

    if not subject_tpl or not html_tpl:
        raise CampaignDomainError(
            "Provide template_id or both subject_template and html_body_template.",
            status_code=422,
        )

    try:
        validate_template_syntax(subject_tpl, html_tpl, text_tpl)
        for step in payload.followups:
            validate_template_syntax(
                step.subject_template, step.html_body_template, step.text_body_template
            )
    except TemplateRenderError as exc:
        raise CampaignDomainError(str(exc), status_code=422) from exc

    now = _utc_now()
    scheduled_at = _ensure_aware_utc(payload.scheduled_at)
    if payload.start_now:
        initial_status = "running"
        started_at = now
    elif scheduled_at is not None:
        initial_status = "scheduled"
        started_at = None
    else:
        initial_status = "draft"
        started_at = None

    adv = dict(payload.advanced_settings or {})
    campaign = Campaign(
        user_id=user.id,
        google_account_id=account.id if account else None,
        provider_type=payload.provider_type,
        sending_profile_id=sending_profile.id if sending_profile else None,
        contact_list_id=contact_list.id,
        template_id=payload.template_id,
        name=payload.name.strip(),
        subject_template=subject_tpl,
        html_body_template=html_tpl,
        text_body_template=text_tpl,
        status=initial_status,
        scheduled_at=scheduled_at,
        started_at=started_at,
        daily_limit=payload.daily_limit,
        delay_min_seconds=payload.delay_min_seconds,
        delay_max_seconds=payload.delay_max_seconds,
        max_retries=payload.max_retries,
        action_mode=payload.action_mode,
        track_opens=payload.track_opens,
        track_clicks=payload.track_clicks,
        reply_to=payload.reply_to.strip() if payload.reply_to and payload.reply_to.strip() else None,
        preview_text=(
            payload.preview_text.strip()
            if payload.preview_text and payload.preview_text.strip()
            else None
        ),
        send_as_replies=payload.send_as_replies,
        verify_emails=payload.verify_emails,
        advanced_settings=adv,
    )
    db.add(campaign)
    db.flush()

    for step in payload.followups:
        db.add(
            FollowupSequence(
                campaign_id=campaign.id,
                step_number=step.step_number,
                delay_hours=step.delay_hours,
                subject_template=step.subject_template,
                html_body_template=step.html_body_template,
                text_body_template=step.text_body_template,
                stop_on_reply=step.stop_on_reply,
                stop_on_bounce=step.stop_on_bounce,
                stop_on_unsubscribe=step.stop_on_unsubscribe,
                stop_on_open=step.stop_on_open,
                stop_on_click=step.stop_on_click,
                send_to_everyone=step.send_to_everyone,
                new_thread=step.new_thread,
            )
        )

    # Precompute campaign-level QuillPilot Advanced suppression rules.
    suppressed_by_campaign_emails: set[str] = set()
    supp_cids = [str(cid) for cid in adv.get("suppression_campaign_ids", []) if cid]
    if supp_cids:
        prior_emails = (
            db.query(CampaignRecipient.email)
            .filter(CampaignRecipient.campaign_id.in_(supp_cids))
            .all()
        )
        suppressed_by_campaign_emails = {row[0].lower() for row in prior_emails}

    supp_domains: set[str] = set()
    supp_exact_emails: set[str] = set()
    for token in adv.get("suppression_domains", []):
        cleaned = str(token).strip().lower()
        if not cleaned:
            continue
        if "@" in cleaned and not cleaned.startswith("@"):
            supp_exact_emails.add(cleaned)
        else:
            supp_domains.add(cleaned.lstrip("@"))

    recent_sent_emails: set[str] = set()
    supp_days = adv.get("suppression_days")
    if isinstance(supp_days, int) and supp_days > 0:
        cutoff = now - timedelta(days=supp_days)
        recent_rows = (
            db.query(EmailEvent.email)
            .filter(
                EmailEvent.user_id == user.id,
                EmailEvent.event_type == "sent",
                EmailEvent.occurred_at >= cutoff,
            )
            .all()
        )
        recent_sent_emails = {row[0].lower() for row in recent_rows}

    # Optional MultiSend sender rotation pool across owned Gmail accounts and SMTP/SES profiles.
    multisend_senders: list[tuple[str, str | None, str | None]] = []
    raw_acc_pool = [str(aid) for aid in adv.get("multisend_account_ids", []) if aid]
    if raw_acc_pool:
        owned_acc_ids = {
            row[0]
            for row in db.query(GoogleAccount.id)
            .filter(
                GoogleAccount.user_id == user.id,
                GoogleAccount.is_connected.is_(True),
                GoogleAccount.id.in_(raw_acc_pool),
            )
            .all()
        }
        for aid in raw_acc_pool:
            if aid in owned_acc_ids:
                multisend_senders.append(("gmail", aid, None))

    raw_prof_pool = [str(pid) for pid in adv.get("multisend_profile_ids", []) if pid]
    if raw_prof_pool:
        owned_profiles = dict(
            db.query(SendingProfile.id, SendingProfile.provider_type)
            .filter(
                SendingProfile.user_id == user.id,
                SendingProfile.is_active.is_(True),
                SendingProfile.id.in_(raw_prof_pool),
            )
            .all()
        )
        for pid in raw_prof_pool:
            if pid in owned_profiles:
                multisend_senders.append((owned_profiles[pid], None, pid))

    ab_enabled = bool(adv.get("ab_test_enabled")) and bool(str(adv.get("ab_subject_b") or "").strip())
    ab_subject_b = str(adv.get("ab_subject_b") or "").strip()
    ab_split_pct = max(10, min(90, int(adv.get("ab_split_pct") or 50)))

    recipient_status = "queued" if initial_status == "running" else "pending"
    max_attempts = payload.max_retries + 1

    for idx, contact in enumerate(contacts):
        use_variant_b = ab_enabled and ((idx * 100) // max(1, len(contacts))) >= ab_split_pct
        effective_subject_tpl = ab_subject_b if use_variant_b else subject_tpl
        rendered = render_for_contact(
            subject_template=effective_subject_tpl,
            html_body_template=html_tpl,
            text_body_template=text_tpl,
            contact=contact,
        )
        rendered_html = rendered.html_body
        if campaign.preview_text:
            preheader = (
                '<div style="display:none;font-size:1px;line-height:1px;max-height:0px;'
                'max-width:0px;opacity:0;overflow:hidden;">'
                f"{html.escape(campaign.preview_text)}</div>"
            )
            rendered_html = f"{preheader}{rendered_html}"

        prior_thread_id: str | None = None
        if campaign.send_as_replies:
            prior_rec = (
                db.query(CampaignRecipient)
                .join(Campaign, Campaign.id == CampaignRecipient.campaign_id)
                .filter(
                    Campaign.user_id == user.id,
                    CampaignRecipient.email == contact.email.lower(),
                    CampaignRecipient.thread_id.is_not(None),
                )
                .order_by(CampaignRecipient.sent_at.desc())
                .first()
            )
            if prior_rec:
                prior_thread_id = prior_rec.thread_id

        email_lower = contact.email.strip().lower()
        domain_part = email_lower.split("@", 1)[1] if "@" in email_lower else ""
        suppressed_entry = is_suppressed(db, user.id, contact.email)

        skip_reason: str | None = None
        if suppressed_entry:
            skip_reason = f"Suppressed ({suppressed_entry.reason})"
        elif email_lower in suppressed_by_campaign_emails:
            skip_reason = "Suppressed (past campaign filter)"
        elif email_lower in supp_exact_emails or domain_part in supp_domains:
            skip_reason = "Suppressed (domain/email filter)"
        elif email_lower in recent_sent_emails:
            skip_reason = f"Suppressed (emailed within last {supp_days} days)"
        elif campaign.verify_emails and domain_part and not _domain_accepts_mail(domain_part):
            skip_reason = f"Verification failed (no valid mail MX record for {domain_part})"

        is_skipped = skip_reason is not None
        rec_state = "cancelled" if is_skipped else recipient_status
        rec_err = skip_reason

        job_provider, assigned_account_id, assigned_profile_id = (
            multisend_senders[idx % len(multisend_senders)]
            if multisend_senders
            else (
                payload.provider_type,
                account.id if account else None,
                sending_profile.id if sending_profile else None,
            )
        )

        prior_bounce_suppressed = bool(suppressed_entry and suppressed_entry.reason == "bounce")

        recipient = CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact.id,
            email=contact.email,
            rendered_subject=rendered.subject,
            rendered_html=rendered_html,
            rendered_text=rendered.text_body,
            thread_id=prior_thread_id,
            status=rec_state,
            bounced_at=_utc_now() if prior_bounce_suppressed else None,
            last_error=rec_err,
        )
        db.add(recipient)
        db.flush()

        job = EmailJob(
            campaign_id=campaign.id,
            campaign_recipient_id=recipient.id,
            google_account_id=assigned_account_id,
            provider_type=job_provider,
            sending_profile_id=assigned_profile_id,
            step_number=0,
            idempotency_key=f"camp:{campaign.id}:rec:{recipient.id}:step:0",
            status="cancelled" if is_skipped else "queued",
            attempt_count=0,
            max_attempts=max_attempts,
            last_error_code="suppressed" if is_skipped else None,
            last_error_message=rec_err,
        )
        db.add(job)

        if is_skipped:
            record_email_event(
                db,
                user_id=user.id,
                campaign_id=campaign.id,
                campaign_recipient_id=recipient.id,
                email=contact.email,
                event_type="suppressed",
                event_metadata={"reason": skip_reason},
            )

    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.created",
        entity_type="campaign",
        entity_id=campaign.id,
        details={
            "recipient_count": len(contacts),
            "followup_steps": len(payload.followups),
            "status": initial_status,
        },
    )
    db.commit()
    db.refresh(campaign)
    return campaign


def add_followup_step(
    db: Session, user: User, campaign_id: str, step: FollowupStepInput
) -> FollowupSequence:
    """Attach a follow-up step to an existing campaign."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    if campaign.status in ("completed", "cancelled"):
        raise CampaignDomainError(
            f"Cannot add follow-up to a '{campaign.status}' campaign.", status_code=409
        )

    try:
        validate_template_syntax(
            step.subject_template, step.html_body_template, step.text_body_template
        )
    except TemplateRenderError as exc:
        raise CampaignDomainError(str(exc), status_code=422) from exc

    existing = (
        db.query(FollowupSequence)
        .filter(
            FollowupSequence.campaign_id == campaign.id,
            FollowupSequence.step_number == step.step_number,
        )
        .first()
    )
    if existing:
        raise CampaignDomainError(
            f"Follow-up step {step.step_number} already exists for this campaign.",
            status_code=409,
        )

    seq = FollowupSequence(
        campaign_id=campaign.id,
        step_number=step.step_number,
        delay_hours=step.delay_hours,
        subject_template=step.subject_template,
        html_body_template=step.html_body_template,
        text_body_template=step.text_body_template,
        stop_on_reply=step.stop_on_reply,
        stop_on_bounce=step.stop_on_bounce,
        stop_on_unsubscribe=step.stop_on_unsubscribe,
        stop_on_open=step.stop_on_open,
        stop_on_click=step.stop_on_click,
    )
    db.add(seq)
    db.flush()

    # If initial messages were already sent for some recipients, schedule this follow-up for eligible ones.
    sent_recipients = (
        db.query(CampaignRecipient)
        .filter(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status == "sent",
            CampaignRecipient.sent_at.is_not(None),
        )
        .all()
    )
    for rec in sent_recipients:
        if _should_skip_followup(rec, seq):
            continue
        _create_followup_job_if_missing(db, campaign, rec, seq, base_time=rec.sent_at or _utc_now())

    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.followup_added",
        entity_type="campaign",
        entity_id=campaign.id,
        details={"step_number": step.step_number, "delay_hours": step.delay_hours},
    )
    db.commit()
    db.refresh(seq)
    return seq


def start_campaign(db: Session, user: User, campaign_id: str) -> tuple[Campaign, list[str]]:
    """Transition a draft/scheduled campaign to running and return queued job IDs."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    if campaign.status not in ("draft", "scheduled"):
        raise CampaignDomainError(
            f"Cannot start campaign in '{campaign.status}' state.", status_code=409
        )

    campaign.status = "running"
    campaign.started_at = campaign.started_at or _utc_now()

    jobs = (
        db.query(EmailJob)
        .filter(
            EmailJob.campaign_id == campaign.id,
            EmailJob.step_number == 0,
            EmailJob.status.in_(["queued", "retry_scheduled"]),
        )
        .order_by(EmailJob.created_at.asc())
        .all()
    )
    for job in jobs:
        job.status = "queued"
        job.recipient.status = "queued"

    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.started",
        entity_type="campaign",
        entity_id=campaign.id,
        details={"queued_jobs": len(jobs)},
    )
    db.commit()
    db.refresh(campaign)
    return campaign, [j.id for j in jobs]


def pause_campaign(db: Session, user: User, campaign_id: str) -> Campaign:
    """Pause a running or scheduled campaign."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    if campaign.status not in ("running", "scheduled"):
        raise CampaignDomainError(
            f"Cannot pause campaign in '{campaign.status}' state.", status_code=409
        )
    campaign.status = "paused"
    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.paused",
        entity_type="campaign",
        entity_id=campaign.id,
    )
    db.commit()
    db.refresh(campaign)
    return campaign


def resume_campaign(db: Session, user: User, campaign_id: str) -> tuple[Campaign, list[str]]:
    """Resume a paused campaign and return remaining due queued job IDs."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    if campaign.status != "paused":
        raise CampaignDomainError(
            f"Cannot resume campaign in '{campaign.status}' state.", status_code=409
        )
    campaign.status = "running"
    campaign.started_at = campaign.started_at or _utc_now()

    now = _utc_now()
    jobs = (
        db.query(EmailJob)
        .filter(
            EmailJob.campaign_id == campaign.id,
            EmailJob.status.in_(["queued", "retry_scheduled"]),
        )
        .order_by(EmailJob.created_at.asc())
        .all()
    )
    dispatch_ids: list[str] = []
    for job in jobs:
        next_at = _ensure_aware_utc(job.next_attempt_at)
        if job.step_number >= 1 and next_at and next_at > now:
            # Keep future follow-ups scheduled at their planned time.
            continue
        job.status = "queued"
        if job.step_number == 0:
            job.recipient.status = "queued"
        dispatch_ids.append(job.id)

    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.resumed",
        entity_type="campaign",
        entity_id=campaign.id,
        details={"queued_jobs": len(dispatch_ids)},
    )
    db.commit()
    db.refresh(campaign)
    return campaign, dispatch_ids


def cancel_campaign(db: Session, user: User, campaign_id: str) -> tuple[Campaign, int]:
    """Cancel a campaign and mark all unfinished jobs/recipients cancelled."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    if campaign.status in ("completed", "cancelled"):
        raise CampaignDomainError(
            f"Campaign is already '{campaign.status}'.", status_code=409
        )

    campaign.status = "cancelled"
    campaign.completed_at = _utc_now()

    jobs = (
        db.query(EmailJob)
        .filter(
            EmailJob.campaign_id == campaign.id,
            EmailJob.status.in_(["queued", "retry_scheduled"]),
        )
        .all()
    )
    for job in jobs:
        job.status = "cancelled"
        if job.step_number == 0 and job.recipient.status in ("pending", "queued"):
            job.recipient.status = "cancelled"

    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.cancelled",
        entity_type="campaign",
        entity_id=campaign.id,
        details={"cancelled_jobs": len(jobs)},
    )
    db.commit()
    db.refresh(campaign)
    return campaign, len(jobs)


def retry_failed_jobs(
    db: Session,
    user: User,
    campaign_id: str,
    include_ambiguous: bool = False,
) -> tuple[Campaign, list[str]]:
    """Safely reset failed (and optionally ambiguous) jobs back to queued."""
    campaign = get_owned_campaign(db, user.id, campaign_id)
    if campaign.status == "cancelled":
        raise CampaignDomainError("Cannot retry jobs of a cancelled campaign.", status_code=409)

    target_statuses = ["failed", "ambiguous"] if include_ambiguous else ["failed"]
    jobs = (
        db.query(EmailJob)
        .filter(
            EmailJob.campaign_id == campaign.id,
            EmailJob.status.in_(target_statuses),
        )
        .order_by(EmailJob.created_at.asc())
        .all()
    )
    if not jobs:
        return campaign, []

    campaign.status = "running"
    campaign.completed_at = None

    for job in jobs:
        job.status = "queued"
        job.attempt_count = 0
        job.next_attempt_at = None
        job.last_error_code = None
        job.last_error_message = None
        if job.step_number == 0:
            job.recipient.status = "queued"
            job.recipient.last_error = None

    record_audit_log(
        db,
        user_id=user.id,
        action="campaign.retried_failed",
        entity_type="campaign",
        entity_id=campaign.id,
        details={"retried_jobs": len(jobs), "include_ambiguous": include_ambiguous},
    )
    db.commit()
    db.refresh(campaign)
    return campaign, [j.id for j in jobs]


def execute_email_job(
    db: Session,
    job_id: str,
    oauth_service: GoogleOAuthService | None = None,
    rate_limiter: AccountRateLimiter | None = None,
    provider_factory: Callable[[str], GmailProviderAdapter] | None = None,
) -> str:
    """Execute one idempotent EmailJob (initial or follow-up) with suppression & tracking."""
    job = db.get(EmailJob, job_id)
    if not job:
        return "not_found"

    recipient = job.recipient
    campaign = job.campaign

    # Idempotency guard: never re-send a job already marked succeeded.
    if job.status == "succeeded":
        return "skipped_already_sent"
    if job.step_number == 0 and (
        recipient.status == "sent" or recipient.provider_message_id is not None
    ):
        job.status = "succeeded"
        db.commit()
        return "skipped_already_sent"

    if job.status in ("cancelled", "ambiguous", "failed", "in_progress"):
        return f"skipped_{job.status}"

    if campaign.status != "running":
        return "skipped_campaign_not_running"

    now = _utc_now()
    next_attempt = _ensure_aware_utc(job.next_attempt_at)
    if job.status == "retry_scheduled" and next_attempt and now < next_attempt:
        return "deferred_until_next_attempt"

    # Suppression check before every initial and follow-up send.
    suppressed = is_suppressed(db, campaign.user_id, recipient.email)
    if suppressed:
        job.status = "cancelled"
        job.last_error_code = "suppressed"
        job.last_error_message = f"Suppressed ({suppressed.reason})"
        if job.step_number == 0:
            recipient.status = "cancelled"
            recipient.last_error = job.last_error_message
        record_email_event(
            db,
            user_id=campaign.user_id,
            campaign_id=campaign.id,
            campaign_recipient_id=recipient.id,
            email=recipient.email,
            event_type="suppressed",
            event_metadata={"reason": suppressed.reason, "step_number": job.step_number},
        )
        db.commit()
        _finalize_campaign_if_done(db, campaign)
        return "skipped_suppressed"

    # Follow-up stop conditions check.
    seq: FollowupSequence | None = None
    if job.step_number >= 1:
        seq = (
            db.get(FollowupSequence, job.followup_sequence_id)
            if job.followup_sequence_id
            else None
        )
        if seq and _should_skip_followup(recipient, seq):
            job.status = "cancelled"
            job.last_error_code = "followup_stopped"
            job.last_error_message = "Stopped by reply, bounce, or unsubscribe."
            db.commit()
            _finalize_campaign_if_done(db, campaign)
            return "skipped_followup_stopped"

    effective_provider = job.provider_type or campaign.provider_type
    effective_account_id = (
        (job.google_account_id or campaign.google_account_id)
        if effective_provider == "gmail"
        else None
    )
    effective_profile_id = (
        (job.sending_profile_id or campaign.sending_profile_id)
        if effective_provider != "gmail"
        else None
    )

    limiter = rate_limiter or AccountRateLimiter()
    decision = limiter.check_and_reserve(
        db=db,
        google_account_id=effective_account_id,
        sending_profile_id=effective_profile_id,
        daily_limit=campaign.daily_limit,
        min_spacing_seconds=campaign.delay_min_seconds,
    )
    if not decision.allowed:
        job.status = "retry_scheduled"
        job.next_attempt_at = now + timedelta(seconds=max(1, decision.retry_after_seconds))
        job.last_error_code = "rate_limited"
        job.last_error_message = decision.reason
        if job.step_number == 0:
            recipient.status = "queued"
            recipient.last_error = decision.reason
        db.commit()
        return "rate_limited"

    # Determine subject & body for initial vs follow-up step.
    if job.step_number == 0:
        raw_subject = recipient.rendered_subject
        raw_html = recipient.rendered_html
        raw_text = recipient.rendered_text
    else:
        if not seq:
            _mark_terminal_failure(db, job, recipient, "missing_sequence", "Follow-up step missing.")
            _finalize_campaign_if_done(db, campaign)
            return "failed"
        contact = db.get(Contact, recipient.contact_id)
        if not contact:
            _mark_terminal_failure(db, job, recipient, "missing_contact", "Contact deleted.")
            _finalize_campaign_if_done(db, campaign)
            return "failed"
        subject_tpl = seq.subject_template or f"Re: {recipient.rendered_subject}"
        rendered = render_for_contact(
            subject_template=subject_tpl,
            html_body_template=seq.html_body_template,
            text_body_template=seq.text_body_template,
            contact=contact,
        )
        raw_subject = rendered.subject
        raw_html = rendered.html_body
        raw_text = rendered.text_body

    # Mark in_progress before calling the external provider API.
    job.status = "in_progress"
    job.attempt_count += 1
    job.locked_at = now
    if job.step_number == 0:
        recipient.status = "sending"
    db.commit()

    sender_email, adapter, account_for_refresh = _resolve_sender_and_adapter(
        db=db,
        campaign=campaign,
        job_provider_type=effective_provider,
        job_google_account_id=effective_account_id,
        job_sending_profile_id=effective_profile_id,
        oauth_service=oauth_service,
        provider_factory=provider_factory,
    )
    if adapter is None or sender_email is None:
        _mark_terminal_failure(
            db,
            job,
            recipient,
            "401" if effective_provider == "gmail" else "provider_missing",
            "Sending account or profile unavailable / unauthorized.",
        )
        _finalize_campaign_if_done(db, campaign)
        return "failed"

    tracked_html, tracked_text, unsub_headers = apply_tracking_and_unsubscribe(
        html_body=raw_html,
        text_body=raw_text,
        user_id=campaign.user_id,
        campaign_id=campaign.id,
        recipient_id=recipient.id,
        recipient_email=recipient.email,
        track_opens=campaign.track_opens,
        track_clicks=campaign.track_clicks,
    )

    headers = {
        "X-Idempotency-Key": job.idempotency_key,
        "X-QuillPilot-Campaign-ID": campaign.id,
        "X-QuillPilot-Recipient-ID": recipient.id,
        **unsub_headers,
    }
    if campaign.reply_to:
        headers["Reply-To"] = campaign.reply_to

    use_thread_id: str | None = None
    if effective_provider == "gmail":
        if job.step_number == 0 and campaign.send_as_replies:
            use_thread_id = recipient.thread_id
        elif job.step_number >= 1 and not (seq and seq.new_thread):
            use_thread_id = recipient.thread_id

    sender_name = _resolve_sender_display_name(
        db=db,
        campaign=campaign,
        effective_provider=effective_provider,
        account=account_for_refresh,
        profile_id=effective_profile_id,
    )
    email_payload = EmailPayload(
        sender_email=sender_email,
        sender_name=sender_name,
        recipient_email=recipient.email,
        subject=raw_subject,
        html_body=tracked_html,
        text_body=tracked_text,
        headers=headers,
        thread_id=use_thread_id,
        idempotency_key=job.idempotency_key,
    )

    is_draft_mode = campaign.action_mode == "drafts" and effective_provider == "gmail"
    if is_draft_mode and isinstance(adapter, GmailProviderAdapter):
        result = adapter.create_draft(email_payload)
    else:
        result = adapter.send_email(email_payload)

    if (
        not result.accepted
        and result.error_code == "401"
        and effective_provider == "gmail"
        and account_for_refresh is not None
    ):
        oauth = oauth_service or GoogleOAuthService()
        make_provider = provider_factory or (lambda token: GmailProviderAdapter(access_token=token))
        try:
            refreshed = oauth.get_valid_access_token(
                db=db, account=account_for_refresh, force_refresh=True
            )
            refreshed_adapter = make_provider(refreshed)
            if is_draft_mode and isinstance(refreshed_adapter, GmailProviderAdapter):
                result = refreshed_adapter.create_draft(email_payload)
            else:
                result = refreshed_adapter.send_email(email_payload)
        except (OAuthConfigurationError, OAuthFlowError) as exc:
            _mark_terminal_failure(db, job, recipient, "401", str(exc))
            _finalize_campaign_if_done(db, campaign)
            return "failed"

    if result.accepted:
        sent_at = _utc_now()
        job.status = "succeeded"
        job.provider_message_id = result.provider_message_id
        job.last_error_code = None
        job.last_error_message = None
        job.next_attempt_at = None

        if job.step_number == 0:
            recipient.status = "draft_created" if is_draft_mode else "sent"
            recipient.provider_message_id = result.provider_message_id
            recipient.thread_id = result.thread_id
            recipient.sent_at = sent_at
            recipient.last_error = None
            if not is_draft_mode:
                _schedule_followups_for_recipient(db, campaign, recipient, sent_at, sender_job=job)

        record_email_event(
            db,
            user_id=campaign.user_id,
            campaign_id=campaign.id,
            campaign_recipient_id=recipient.id,
            email=recipient.email,
            event_type="draft_created" if is_draft_mode else "sent",
            provider_message_id=result.provider_message_id,
            thread_id=result.thread_id or recipient.thread_id,
            event_metadata={"step_number": job.step_number, "action_mode": campaign.action_mode},
            occurred_at=sent_at,
        )
        db.commit()
        _finalize_campaign_if_done(db, campaign)
        return "draft_created" if is_draft_mode else "sent"

    outcome = classify_failure(result.error_code, result.retryable)
    error_msg = result.error_message or "Email send failed."

    if outcome == "ambiguous":
        job.status = "ambiguous"
        job.last_error_code = result.error_code
        job.last_error_message = error_msg
        if job.step_number == 0:
            recipient.status = "ambiguous"
            recipient.last_error = error_msg
        db.commit()
        _finalize_campaign_if_done(db, campaign)
        return "ambiguous"

    if outcome == "retry_scheduled" and job.attempt_count < job.max_attempts:
        backoff = compute_backoff_seconds(job.attempt_count)
        job.status = "retry_scheduled"
        job.next_attempt_at = _utc_now() + timedelta(seconds=backoff)
        job.last_error_code = result.error_code
        job.last_error_message = error_msg
        if job.step_number == 0:
            recipient.status = "queued"
            recipient.last_error = f"Retry scheduled ({result.error_code}): {error_msg}"
        db.commit()
        return "retry_scheduled"

    _mark_terminal_failure(db, job, recipient, result.error_code or "error", error_msg)
    _finalize_campaign_if_done(db, campaign)
    return "failed"


def _resolve_sender_display_name(
    *,
    db: Session,
    campaign: Campaign,
    effective_provider: str,
    account: GoogleAccount | None,
    profile_id: str | None,
) -> str | None:
    adv = campaign.advanced_settings or {}
    custom = str(adv.get("sender_name") or "").strip()
    if custom:
        return custom
    if effective_provider == "gmail" and account and account.display_name:
        return account.display_name.strip() or None
    if effective_provider != "gmail" and profile_id:
        prof = db.get(SendingProfile, profile_id)
        cfg_name = str((prof.config or {}).get("sender_name") or "").strip() if prof else ""
        if cfg_name:
            return cfg_name
    user = db.get(User, campaign.user_id)
    return user.full_name.strip() if user and user.full_name else None


def _resolve_sender_and_adapter(
    *,
    db: Session,
    campaign: Campaign,
    job_provider_type: str | None = None,
    job_google_account_id: str | None = None,
    job_sending_profile_id: str | None = None,
    oauth_service: GoogleOAuthService | None,
    provider_factory: Callable[[str], EmailProviderAdapter] | None,
) -> tuple[str | None, EmailProviderAdapter | None, GoogleAccount | None]:
    """Instantiate Gmail, SMTP, or Amazon SES adapter for the campaign or MultiSend job."""
    effective_provider = job_provider_type or campaign.provider_type
    if effective_provider == "gmail":
        target_account_id = job_google_account_id or campaign.google_account_id
        if not target_account_id:
            return None, None, None
        account = db.get(GoogleAccount, target_account_id)
        if not account:
            return None, None, None
        oauth = oauth_service or GoogleOAuthService()
        try:
            access_token = oauth.get_valid_access_token(db=db, account=account)
        except (OAuthConfigurationError, OAuthFlowError):
            return None, None, None
        make_provider = provider_factory or (lambda token: GmailProviderAdapter(access_token=token))
        return account.email, make_provider(access_token), account

    target_profile_id = job_sending_profile_id or campaign.sending_profile_id
    if not target_profile_id:
        return None, None, None
    profile = db.get(SendingProfile, target_profile_id)
    if not profile or not profile.is_active:
        return None, None, None

    if provider_factory is not None:
        return profile.sender_email, provider_factory(profile.id), None

    creds = json.loads(TokenCipher().decrypt(profile.encrypted_credentials))
    cfg = profile.config or {}

    if profile.provider_type == "smtp":
        return (
            profile.sender_email,
            SMTPProviderAdapter(
                host=str(cfg.get("host") or ""),
                port=int(cfg.get("port") or 587),
                username=str(creds.get("username") or ""),
                password=str(creds.get("password") or ""),
                use_tls=bool(cfg.get("use_tls", True)),
                use_ssl=bool(cfg.get("use_ssl", False)),
            ),
            None,
        )

    if profile.provider_type == "ses":
        return (
            profile.sender_email,
            SESProviderAdapter(
                region=str(cfg.get("region") or "us-east-1"),
                access_key_id=str(creds.get("access_key_id") or ""),
                secret_access_key=str(creds.get("secret_access_key") or ""),
                configuration_set=cfg.get("configuration_set"),
            ),
            None,
        )

    return None, None, None


def _should_skip_followup(recipient: CampaignRecipient, seq: FollowupSequence) -> bool:
    if seq.stop_on_bounce and recipient.bounced_at is not None:
        return True
    if seq.stop_on_unsubscribe and recipient.unsubscribed_at is not None:
        return True
    if seq.send_to_everyone:
        return False
    if seq.stop_on_reply and recipient.replied_at is not None:
        return True
    if seq.stop_on_open and recipient.open_count > 0:
        return True
    if seq.stop_on_click and recipient.click_count > 0:
        return True
    return False


def _create_followup_job_if_missing(
    db: Session,
    campaign: Campaign,
    recipient: CampaignRecipient,
    seq: FollowupSequence,
    base_time: datetime,
    sender_job: EmailJob | None = None,
) -> None:
    existing = (
        db.query(EmailJob)
        .filter(
            EmailJob.campaign_recipient_id == recipient.id,
            EmailJob.step_number == seq.step_number,
        )
        .first()
    )
    if existing:
        return
    aware_base = _ensure_aware_utc(base_time) or _utc_now()
    db.add(
        EmailJob(
            campaign_id=campaign.id,
            campaign_recipient_id=recipient.id,
            google_account_id=(sender_job.google_account_id if sender_job else campaign.google_account_id),
            provider_type=(sender_job.provider_type if sender_job else campaign.provider_type),
            sending_profile_id=(sender_job.sending_profile_id if sender_job else campaign.sending_profile_id),
            step_number=seq.step_number,
            followup_sequence_id=seq.id,
            idempotency_key=f"camp:{campaign.id}:rec:{recipient.id}:step:{seq.step_number}",
            status="retry_scheduled",
            attempt_count=0,
            max_attempts=campaign.max_retries + 1,
            next_attempt_at=aware_base + timedelta(hours=seq.delay_hours),
        )
    )


def _schedule_followups_for_recipient(
    db: Session,
    campaign: Campaign,
    recipient: CampaignRecipient,
    sent_at: datetime,
    sender_job: EmailJob | None = None,
) -> None:
    sequences = (
        db.query(FollowupSequence)
        .filter(FollowupSequence.campaign_id == campaign.id)
        .order_by(FollowupSequence.step_number.asc())
        .all()
    )
    for seq in sequences:
        if _should_skip_followup(recipient, seq):
            continue
        _create_followup_job_if_missing(
            db,
            campaign,
            recipient,
            seq,
            base_time=sent_at,
            sender_job=sender_job,
        )


def _domain_accepts_mail(domain: str) -> bool:
    """Verify domain has a non-null MX record (or fallback A/AAAA when MX absent is not used)."""
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=3.0)
        for rdata in answers:
            exchange = str(rdata.exchange).strip()
            if exchange and exchange != ".":
                return True
        return False
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return False
    except (dns.exception.Timeout, OSError):
        try:
            socket.getaddrinfo(domain, None)
            return True
        except OSError:
            return False


_HARD_BOUNCE_MARKERS = (
    "550",
    "551",
    "552",
    "553",
    "554",
    "5.1.1",
    "5.1.2",
    "user unknown",
    "unknown user",
    "no such user",
    "does not exist",
    "mailbox unavailable",
    "mailbox not found",
    "recipient address rejected",
    "recipient rejected",
    "bad recipient",
    "address not found",
    "invalid recipient",
    "invalid address",
    "invalid to",
    "domain not found",
    "account disabled",
    "relay access denied",
    "undeliverable",
)


def _is_hard_bounce_error(error_code: str | None, error_message: str | None) -> bool:
    code_lower = (error_code or "").lower()
    msg_lower = (error_message or "").lower()
    if code_lower.startswith("smtp_55") or code_lower in {"550", "551", "552", "553", "554"}:
        return True
    return any(marker in msg_lower or marker in code_lower for marker in _HARD_BOUNCE_MARKERS)


def _mark_terminal_failure(
    db: Session,
    job: EmailJob,
    recipient: CampaignRecipient,
    error_code: str,
    error_message: str,
) -> None:
    job.status = "failed"
    job.last_error_code = error_code
    job.last_error_message = error_message
    job.next_attempt_at = None
    if job.step_number == 0:
        recipient.status = "failed"
        recipient.last_error = error_message

    if _is_hard_bounce_error(error_code, error_message) and recipient.bounced_at is None:
        campaign = job.campaign
        recipient.bounced_at = _utc_now()
        cancel_pending_followups_for_recipient(db, recipient.id, reason="bounce")
        add_to_suppression_list(
            db,
            user_id=campaign.user_id,
            email=recipient.email,
            reason="bounce",
            source=f"hard_bounce_{campaign.provider_type}",
        )
        record_email_event(
            db,
            user_id=campaign.user_id,
            campaign_id=campaign.id,
            campaign_recipient_id=recipient.id,
            email=recipient.email,
            event_type="bounce",
            event_metadata={"error_code": error_code, "reason": error_message[:240]},
        )
    db.commit()


def _finalize_campaign_if_done(db: Session, campaign: Campaign) -> None:
    db.refresh(campaign)
    if campaign.status != "running":
        return
    remaining = (
        db.query(func.count(EmailJob.id))
        .filter(
            EmailJob.campaign_id == campaign.id,
            EmailJob.status.in_(["queued", "in_progress", "retry_scheduled"]),
        )
        .scalar()
        or 0
    )
    if int(remaining) == 0:
        campaign.status = "completed"
        campaign.completed_at = _utc_now()
        db.commit()


def activate_due_scheduled_campaigns(db: Session) -> list[str]:
    """Move due scheduled campaigns to running and return their job IDs."""
    now = _utc_now()
    due_campaigns = (
        db.query(Campaign)
        .filter(
            Campaign.status == "scheduled",
            Campaign.scheduled_at.is_not(None),
            Campaign.scheduled_at <= now,
        )
        .all()
    )
    activated_job_ids: list[str] = []
    for campaign in due_campaigns:
        campaign.status = "running"
        campaign.started_at = campaign.started_at or now
        jobs = (
            db.query(EmailJob)
            .filter(
                EmailJob.campaign_id == campaign.id,
                EmailJob.step_number == 0,
                EmailJob.status == "queued",
            )
            .order_by(EmailJob.created_at.asc())
            .all()
        )
        for job in jobs:
            job.recipient.status = "queued"
            activated_job_ids.append(job.id)
        record_audit_log(
            db,
            user_id=campaign.user_id,
            action="campaign.schedule_triggered",
            entity_type="campaign",
            entity_id=campaign.id,
            details={"queued_jobs": len(jobs)},
        )
    if due_campaigns:
        db.commit()
    return activated_job_ids


def find_due_retry_job_ids(db: Session) -> list[str]:
    """Claim due retry_scheduled jobs as queued and return their IDs for running campaigns."""
    now = _utc_now()
    jobs = (
        db.query(EmailJob)
        .join(EmailJob.campaign)
        .filter(
            Campaign.status == "running",
            EmailJob.status == "retry_scheduled",
            EmailJob.next_attempt_at.is_not(None),
            EmailJob.next_attempt_at <= now,
        )
        .all()
    )
    job_ids: list[str] = []
    for job in jobs:
        job.status = "queued"
        job_ids.append(job.id)
    if job_ids:
        db.commit()
    return job_ids


def compute_staggered_countdowns(
    job_ids: list[str], delay_min: int, delay_max: int
) -> list[tuple[str, int]]:
    """Assign cumulative jittered countdown offsets (in seconds) across recipient jobs."""
    plan: list[tuple[str, int]] = []
    cumulative = 0
    for idx, job_id in enumerate(job_ids):
        if idx > 0 and delay_max > 0:
            cumulative += random.randint(delay_min, delay_max)
        plan.append((job_id, cumulative))
    return plan
