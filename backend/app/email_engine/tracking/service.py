"""Open/click tracking, RFC 8058 unsubscribe, suppression list, and event recording."""

from datetime import datetime, timezone
import html
import re
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.analytics.models import EmailEvent, SuppressionEntry
from app.campaigns.models import CampaignRecipient, EmailJob
from app.core.config import get_settings
from app.core.security import create_signed_token, verify_signed_token

# 1x1 transparent GIF bytes
TRANSPARENT_GIF_1X1 = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!"
    b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
    b"\x00\x02\x02D\x01\x00;"
)

HREF_PATTERN = re.compile(r'(<a\b[^>]*?\bhref\s*=\s*)(["\'])(.*?)\2', re.IGNORECASE | re.DOTALL)
HTML_SPLIT_PATTERN = re.compile(r"(<a\b[^>]*>.*?</a>|<[^>]+>)", re.IGNORECASE | re.DOTALL)
BARE_URL_PATTERN = re.compile(r"(https?://(?:(?!&nbsp;)[^\s<>\"'])+)", re.IGNORECASE)
TRACKING_TOKEN_TTL_SECONDS = 60 * 60 * 24 * 180  # 180 days


def _linkify_bare_urls(html_body: str) -> str:
    """Wrap bare plain-text HTTP/HTTPS URLs into <a> tags before click tracking rewrites."""
    parts = HTML_SPLIT_PATTERN.split(html_body)
    for idx in range(0, len(parts), 2):
        segment = parts[idx]
        if not segment:
            continue

        def _wrap(match: re.Match[str]) -> str:
            raw = match.group(1)
            trimmed = raw.rstrip(".,;:!?)")
            trailing = raw[len(trimmed) :]
            if not trimmed:
                return raw
            escaped = html.escape(trimmed, quote=True)
            return f'<a href="{escaped}">{html.escape(trimmed)}</a>{trailing}'

        parts[idx] = BARE_URL_PATTERN.sub(_wrap, segment)
    return "".join(parts)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def record_email_event(
    db: Session,
    *,
    user_id: str,
    email: str,
    event_type: str,
    campaign_id: str | None = None,
    campaign_recipient_id: str | None = None,
    provider_message_id: str | None = None,
    thread_id: str | None = None,
    event_metadata: dict | None = None,
    occurred_at: datetime | None = None,
) -> EmailEvent:
    """Create a normalized EmailEvent entry in the current DB session."""
    event = EmailEvent(
        user_id=user_id,
        campaign_id=campaign_id,
        campaign_recipient_id=campaign_recipient_id,
        email=email.strip().lower(),
        event_type=event_type,
        provider_message_id=provider_message_id,
        thread_id=thread_id,
        event_metadata=event_metadata or {},
        occurred_at=occurred_at or _utc_now(),
    )
    db.add(event)
    return event


def is_suppressed(db: Session, user_id: str, email: str) -> SuppressionEntry | None:
    """Check whether an email address is on the user's suppression list."""
    normalized = email.strip().lower()
    return (
        db.query(SuppressionEntry)
        .filter(
            SuppressionEntry.user_id == user_id,
            SuppressionEntry.email == normalized,
        )
        .first()
    )


def add_to_suppression_list(
    db: Session,
    user_id: str,
    email: str,
    reason: str,
    source: str = "system",
) -> SuppressionEntry:
    """Idempotently add an email to the user's suppression list."""
    normalized = email.strip().lower()
    existing = is_suppressed(db, user_id, normalized)
    if existing:
        return existing

    entry = SuppressionEntry(
        user_id=user_id,
        email=normalized,
        reason=reason,
        source=source,
    )
    db.add(entry)
    return entry


def cancel_pending_followups_for_recipient(
    db: Session,
    campaign_recipient_id: str,
    reason: str,
) -> int:
    """Cancel all unfinished follow-up jobs (step_number >= 1) for a recipient."""
    jobs = (
        db.query(EmailJob)
        .filter(
            EmailJob.campaign_recipient_id == campaign_recipient_id,
            EmailJob.step_number >= 1,
            EmailJob.status.in_(["queued", "retry_scheduled"]),
        )
        .all()
    )
    for job in jobs:
        job.status = "cancelled"
        job.last_error_code = reason
        job.last_error_message = f"Follow-up stopped automatically due to {reason}."
    return len(jobs)


def apply_tracking_and_unsubscribe(
    html_body: str,
    text_body: str | None,
    *,
    user_id: str,
    campaign_id: str,
    recipient_id: str,
    recipient_email: str,
    track_opens: bool = True,
    track_clicks: bool = True,
) -> tuple[str, str | None, dict[str, str]]:
    """Inject click redirects (optional), 1x1 pixel (optional), unsubscribe footer, and headers."""
    settings = get_settings()
    base_url = settings.public_base_url.rstrip("/")
    prefix = settings.api_v1_prefix.rstrip("/")

    unsub_token = create_signed_token(
        {
            "purpose": "unsubscribe",
            "uid": user_id,
            "cid": campaign_id,
            "rid": recipient_id,
            "email": recipient_email.strip().lower(),
        },
        expires_in_seconds=TRACKING_TOKEN_TTL_SECONDS,
    )
    unsub_url = f"{base_url}{prefix}/t/u/{unsub_token}"

    def _rewrite_link(match: re.Match[str]) -> str:
        prefix_attr, quote_char, raw_url = match.group(1), match.group(2), match.group(3)
        unescaped = html.unescape(raw_url).strip()
        parsed = urlparse(unescaped)
        if parsed.scheme.lower() not in ("http", "https"):
            return match.group(0)
        if "/t/u/" in unescaped or "/t/c/" in unescaped:
            return match.group(0)
        click_token = create_signed_token(
            {
                "purpose": "click",
                "uid": user_id,
                "cid": campaign_id,
                "rid": recipient_id,
                "url": unescaped,
            },
            expires_in_seconds=TRACKING_TOKEN_TTL_SECONDS,
        )
        tracked_url = f"{base_url}{prefix}/t/c/{click_token}"
        return f"{prefix_attr}{quote_char}{tracked_url}{quote_char}"

    prepared_html = _linkify_bare_urls(html_body) if track_clicks else html_body
    tracked_html = HREF_PATTERN.sub(_rewrite_link, prepared_html) if track_clicks else html_body

    if "{{unsubscribe_url}}" in tracked_html:
        safe_unsub = html.escape(unsub_url, quote=True)
        tracked_html = re.sub(
            r'(?i)(href\s*=\s*["\'])\{\{unsubscribe_url\}\}(["\'])',
            lambda m: f"{m.group(1)}{safe_unsub}{m.group(2)}",
            tracked_html,
        )
        if "{{unsubscribe_url}}" in tracked_html:
            tracked_html = tracked_html.replace(
                "{{unsubscribe_url}}",
                f'<a href="{safe_unsub}">Unsubscribe</a>',
            )

    if track_opens:
        open_token = create_signed_token(
            {
                "purpose": "open",
                "uid": user_id,
                "cid": campaign_id,
                "rid": recipient_id,
            },
            expires_in_seconds=TRACKING_TOKEN_TTL_SECONDS,
        )
        pixel_url = f"{base_url}{prefix}/t/o/{open_token}.gif"
        pixel_tag = (
            f'<img src="{html.escape(pixel_url)}" width="1" height="1" border="0" alt="" '
            'style="width:1px;height:1px;border:0;" />'
        )
        if "</body>" in tracked_html.lower():
            tracked_html = re.sub(
                r"</body>",
                f"{pixel_tag}</body>",
                tracked_html,
                count=1,
                flags=re.IGNORECASE,
            )
        else:
            tracked_html = f"{tracked_html}{pixel_tag}"

    updated_text = text_body
    if updated_text is not None and "{{unsubscribe_url}}" in updated_text:
        updated_text = updated_text.replace("{{unsubscribe_url}}", unsub_url)

    headers = {
        "List-Unsubscribe": f"<{unsub_url}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
    return tracked_html, updated_text, headers


def record_open_by_token(db: Session, token: str, user_agent: str | None = None) -> bool:
    """Validate open token and log an estimated open event."""
    try:
        claims = verify_signed_token(token)
    except ValueError:
        return False

    if claims.get("purpose") != "open" or not claims.get("rid"):
        return False

    recipient = db.get(CampaignRecipient, str(claims["rid"]))
    if not recipient:
        return False

    recipient.open_count += 1
    record_email_event(
        db,
        user_id=str(claims["uid"]),
        campaign_id=str(claims.get("cid") or recipient.campaign_id),
        campaign_recipient_id=recipient.id,
        email=recipient.email,
        event_type="open",
        event_metadata={"estimated": True, "user_agent": (user_agent or "")[:200]},
    )
    db.commit()
    return True


def resolve_click_by_token(
    db: Session, token: str, user_agent: str | None = None
) -> str | None:
    """Validate signed click token, log estimated click event, and return destination URL."""
    try:
        claims = verify_signed_token(token)
    except ValueError:
        return None

    if claims.get("purpose") != "click" or not claims.get("url"):
        return None

    target_url = str(claims["url"])
    parsed = urlparse(target_url)
    if parsed.scheme.lower() not in ("http", "https"):
        return None

    rid = claims.get("rid")
    if rid:
        recipient = db.get(CampaignRecipient, str(rid))
        if recipient:
            recipient.click_count += 1
            record_email_event(
                db,
                user_id=str(claims["uid"]),
                campaign_id=str(claims.get("cid") or recipient.campaign_id),
                campaign_recipient_id=recipient.id,
                email=recipient.email,
                event_type="click",
                event_metadata={
                    "estimated": True,
                    "url": target_url,
                    "user_agent": (user_agent or "")[:200],
                },
            )
            db.commit()
    return target_url


def process_unsubscribe_token(db: Session, token: str, source: str = "link") -> str | None:
    """Validate unsubscribe token, suppress future sends, and stop pending follow-ups."""
    try:
        claims = verify_signed_token(token)
    except ValueError:
        return None

    if claims.get("purpose") != "unsubscribe" or not claims.get("uid") or not claims.get("email"):
        return None

    user_id = str(claims["uid"])
    email = str(claims["email"]).lower().strip()
    rid = claims.get("rid")
    cid = claims.get("cid")

    add_to_suppression_list(db, user_id=user_id, email=email, reason="unsubscribe", source=source)

    if rid:
        recipient = db.get(CampaignRecipient, str(rid))
        if recipient:
            if recipient.unsubscribed_at is None:
                recipient.unsubscribed_at = _utc_now()
            cancel_pending_followups_for_recipient(db, recipient.id, reason="unsubscribe")

    record_email_event(
        db,
        user_id=user_id,
        campaign_id=str(cid) if cid else None,
        campaign_recipient_id=str(rid) if rid else None,
        email=email,
        event_type="unsubscribe",
        event_metadata={"source": source},
    )
    db.commit()
    return email
