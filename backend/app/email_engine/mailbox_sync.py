"""Gmail watch registration, Pub/Sub history sync, reply matching, and bounce DSN parsing."""

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parseaddr
import logging
import re

import httpx
from sqlalchemy.orm import Session

from app.analytics.models import EmailEvent
from app.auth.models import GoogleAccount
from app.auth.service import (
    GMAIL_READONLY_SCOPE,
    GoogleOAuthService,
    OAuthConfigurationError,
    OAuthFlowError,
)
from app.campaigns.models import Campaign, CampaignRecipient
from app.core.config import get_settings
from app.email_engine.tracking.service import (
    add_to_suppression_list,
    cancel_pending_followups_for_recipient,
    record_email_event,
)

logger = logging.getLogger(__name__)

GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

FINAL_RECIPIENT_RE = re.compile(
    r"(?:Final|Original)-Recipient:\s*(?:rfc822|RFC822);\s*([^\s<>]+@[^\s<>]+)",
    re.I,
)
EMAIL_EXTRACT_RE = re.compile(r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)")


class MailboxSyncError(RuntimeError):
    """Raised when Gmail watch or history synchronization fails."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class MailboxSyncSummary:
    """Counters returned after syncing mailbox history."""

    messages_inspected: int = 0
    replies_matched: int = 0
    bounces_matched: int = 0
    followups_cancelled: int = 0
    last_history_id: str | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _require_gmail_read_scope(account: GoogleAccount) -> None:
    scopes = account.oauth_token.scopes.split(" ") if account.oauth_token else []
    if GMAIL_READONLY_SCOPE not in scopes:
        raise MailboxSyncError(
            "gmail.readonly scope is not granted for this account. Reconnect with Gmail read access.",
            status_code=403,
        )


def _request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    **kwargs,
) -> httpx.Response:
    """Execute a Gmail API request with one retry on transient TLS/connect timeout."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            return client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt == 0:
                continue
    raise MailboxSyncError(
        f"Gmail API network/TLS timeout while reaching {url}: {last_exc}",
        status_code=504 if isinstance(last_exc, httpx.TimeoutException) else 502,
    )


def register_gmail_watch(
    db: Session,
    account: GoogleAccount,
    oauth_service: GoogleOAuthService | None = None,
    http_client: httpx.Client | None = None,
) -> tuple[str, datetime | None]:
    """Register or renew Gmail push notifications via Google Cloud Pub/Sub."""
    _require_gmail_read_scope(account)
    settings = get_settings()
    if not settings.gmail_pubsub_topic:
        raise MailboxSyncError(
            "GMAIL_PUBSUB_TOPIC must be configured in .env to register Gmail watch.",
            status_code=400,
        )

    oauth = oauth_service or GoogleOAuthService()
    try:
        access_token = oauth.get_valid_access_token(db=db, account=account)
    except (OAuthConfigurationError, OAuthFlowError) as exc:
        raise MailboxSyncError(str(exc), status_code=401) from exc

    close_client = http_client is None
    client = http_client or httpx.Client(timeout=httpx.Timeout(25.0, connect=15.0))
    try:
        resp = _request_with_retry(
            client,
            "POST",
            f"{GMAIL_API_BASE}/watch",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "topicName": settings.gmail_pubsub_topic,
                "labelIds": ["INBOX"],
            },
        )
    finally:
        if close_client:
            client.close()

    if resp.status_code != 200:
        raise MailboxSyncError(
            f"Gmail watch registration failed ({resp.status_code}): {resp.text}",
            status_code=502,
        )

    data = resp.json()
    history_id = str(data.get("historyId") or "")
    exp_ms = data.get("expiration")
    expiration_dt = (
        datetime.fromtimestamp(int(exp_ms) / 1000, tz=timezone.utc) if exp_ms else None
    )

    if history_id and not account.last_history_id:
        account.last_history_id = history_id
    account.watch_expiration = expiration_dt
    db.commit()
    return history_id, expiration_dt


def sync_mailbox_history(
    db: Session,
    account: GoogleAccount,
    oauth_service: GoogleOAuthService | None = None,
    http_client: httpx.Client | None = None,
) -> MailboxSyncSummary:
    """Pull incremental Gmail mailbox history and match replies and bounces."""
    _require_gmail_read_scope(account)
    oauth = oauth_service or GoogleOAuthService()
    try:
        access_token = oauth.get_valid_access_token(db=db, account=account)
    except (OAuthConfigurationError, OAuthFlowError) as exc:
        raise MailboxSyncError(str(exc), status_code=401) from exc

    close_client = http_client is None
    client = http_client or httpx.Client(timeout=httpx.Timeout(25.0, connect=15.0))
    headers = {"Authorization": f"Bearer {access_token}"}
    summary = MailboxSyncSummary(last_history_id=account.last_history_id)

    try:
        message_ids: list[str] = []
        latest_history_id = account.last_history_id

        if not account.last_history_id:
            profile_resp = _request_with_retry(client, "GET", f"{GMAIL_API_BASE}/profile", headers=headers)
            if profile_resp.status_code == 200:
                latest_history_id = str(profile_resp.json().get("historyId") or "") or None
            list_resp = _request_with_retry(
                client,
                "GET",
                f"{GMAIL_API_BASE}/messages",
                headers=headers,
                params={"q": "in:inbox", "maxResults": 20},
            )
            if list_resp.status_code == 200:
                message_ids = [
                    str(item["id"])
                    for item in list_resp.json().get("messages", [])
                    if item.get("id")
                ]
        else:
            page_token: str | None = None
            while True:
                params: dict[str, str] = {
                    "startHistoryId": account.last_history_id,
                    "historyTypes": "messageAdded",
                }
                if page_token:
                    params["pageToken"] = page_token
                hist_resp = _request_with_retry(
                    client,
                    "GET",
                    f"{GMAIL_API_BASE}/history",
                    headers=headers,
                    params=params,
                )
                if hist_resp.status_code == 404:
                    # History ID expired; reset baseline from profile.
                    profile_resp = _request_with_retry(
                        client, "GET", f"{GMAIL_API_BASE}/profile", headers=headers
                    )
                    if profile_resp.status_code == 200:
                        latest_history_id = str(profile_resp.json().get("historyId") or "") or None
                    break
                if hist_resp.status_code != 200:
                    raise MailboxSyncError(
                        f"Gmail history.list failed ({hist_resp.status_code}): {hist_resp.text}",
                        status_code=502,
                    )
                hist_data = hist_resp.json()
                if hist_data.get("historyId"):
                    latest_history_id = str(hist_data["historyId"])
                for record in hist_data.get("history", []):
                    for added in record.get("messagesAdded", []):
                        msg = added.get("message", {})
                        if msg.get("id"):
                            message_ids.append(str(msg["id"]))
                page_token = hist_data.get("nextPageToken")
                if not page_token:
                    break

        # Also check recent mailer-daemon / postmaster / DSN bounces across All Mail so delayed bounces aren't missed.
        try:
            dsn_resp = _request_with_retry(
                client,
                "GET",
                f"{GMAIL_API_BASE}/messages",
                headers=headers,
                params={
                    "q": (
                        "in:anywhere "
                        '(from:(mailer-daemon OR postmaster) OR '
                        'subject:("Delivery Status Notification" OR "Undelivered" OR "Mail Delivery" OR "Returned mail")) '
                        "newer_than:7d"
                    ),
                    "maxResults": 30,
                },
            )
            if dsn_resp.status_code == 200:
                existing_bounce_ids = {
                    str(row[0])
                    for row in db.query(EmailEvent.provider_message_id)
                    .filter(
                        EmailEvent.user_id == account.user_id,
                        EmailEvent.event_type == "bounce",
                        EmailEvent.provider_message_id.is_not(None),
                    )
                    .all()
                }
                for item in dsn_resp.json().get("messages", []):
                    dsn_id = str(item.get("id") or "")
                    if dsn_id and dsn_id not in existing_bounce_ids:
                        message_ids.append(dsn_id)
        except MailboxSyncError:
            pass

        seen_ids: set[str] = set()
        for msg_id in message_ids:
            if msg_id in seen_ids:
                continue
            seen_ids.add(msg_id)
            msg_resp = _request_with_retry(
                client,
                "GET",
                f"{GMAIL_API_BASE}/messages/{msg_id}",
                headers=headers,
                params={"format": "full"},
            )
            if msg_resp.status_code != 200:
                continue
            summary.messages_inspected += 1
            r_count, b_count, c_count = process_inbound_gmail_message(
                db=db,
                account=account,
                message_data=msg_resp.json(),
            )
            summary.replies_matched += r_count
            summary.bounces_matched += b_count
            summary.followups_cancelled += c_count

        if latest_history_id:
            account.last_history_id = latest_history_id
            summary.last_history_id = latest_history_id
        db.commit()
    finally:
        if close_client:
            client.close()

    return summary


def process_inbound_gmail_message(
    db: Session,
    account: GoogleAccount,
    message_data: dict,
) -> tuple[int, int, int]:
    """Inspect a Gmail message payload and record reply or bounce events."""
    payload = message_data.get("payload") or {}
    headers_map = {
        str(h.get("name") or "").lower(): str(h.get("value") or "")
        for h in payload.get("headers", [])
    }

    _, sender_addr = parseaddr(headers_map.get("from", ""))
    sender_lower = sender_addr.lower().strip()
    account_email = account.email.lower().strip()
    gmail_msg_id = str(message_data.get("id") or "")
    thread_id = str(message_data.get("threadId") or "")
    snippet = str(message_data.get("snippet") or "")
    body_text = _extract_text_parts(payload)
    combined_text = f"{snippet}\n{body_text}"

    # 1. Bounce DSN detection (mailer-daemon / postmaster / delivery-status).
    is_bounce, bounced_candidates = _detect_bounce_candidates(
        headers_map, sender_lower, combined_text, account_email
    )
    if is_bounce:
        recipient = _find_matching_recipient_for_bounce(
            db=db,
            user_id=account.user_id,
            bounced_candidates=bounced_candidates,
            thread_id=thread_id,
        )
        if recipient and recipient.bounced_at is None:
            recipient.bounced_at = _utc_now()
            cancelled = cancel_pending_followups_for_recipient(db, recipient.id, reason="bounce")
            add_to_suppression_list(
                db,
                user_id=account.user_id,
                email=recipient.email,
                reason="bounce",
                source="gmail_dsn",
            )
            record_email_event(
                db,
                user_id=account.user_id,
                campaign_id=recipient.campaign_id,
                campaign_recipient_id=recipient.id,
                email=recipient.email,
                event_type="bounce",
                provider_message_id=gmail_msg_id or None,
                thread_id=thread_id or None,
                event_metadata={"sender": sender_lower, "snippet": snippet[:240]},
            )
            return 0, 1, cancelled
        return 0, 0, 0

    # Ignore messages sent by the account itself when checking replies.
    if not sender_lower or sender_lower == account_email:
        return 0, 0, 0

    # 2. Reply matching via Thread ID, Email Headers (In-Reply-To / References), Subject, or Sender.
    in_reply_to = headers_map.get("in-reply-to", "").strip()
    references_hdr = headers_map.get("references", "").strip()
    reply_subject = headers_map.get("subject", "").strip()
    recipient = _find_matching_recipient_for_reply(
        db=db,
        user_id=account.user_id,
        thread_id=thread_id,
        sender_lower=sender_lower,
        in_reply_to=in_reply_to,
        references_hdr=references_hdr,
        reply_subject=reply_subject,
    )

    if recipient and recipient.replied_at is None:
        recipient.replied_at = _utc_now()
        cancelled = cancel_pending_followups_for_recipient(db, recipient.id, reason="reply")
        record_email_event(
            db,
            user_id=account.user_id,
            campaign_id=recipient.campaign_id,
            campaign_recipient_id=recipient.id,
            email=recipient.email,
            event_type="reply",
            provider_message_id=gmail_msg_id or None,
            thread_id=thread_id or None,
            event_metadata={
                "from": sender_lower,
                "subject": reply_subject[:200],
                "in_reply_to": in_reply_to[:200],
                "references": references_hdr[:240],
                "snippet": snippet[:240],
            },
        )
        return 1, 0, cancelled

    return 0, 0, 0


def _find_matching_recipient_for_reply(
    db: Session,
    *,
    user_id: str,
    thread_id: str,
    sender_lower: str,
    in_reply_to: str,
    references_hdr: str,
    reply_subject: str,
) -> CampaignRecipient | None:
    """Match an inbound email to a sent CampaignRecipient via Thread ID, headers, or sender."""
    base_query = (
        db.query(CampaignRecipient)
        .join(CampaignRecipient.campaign)
        .filter(
            Campaign.user_id == user_id,
            CampaignRecipient.status == "sent",
        )
    )
    if thread_id:
        matched = base_query.filter(CampaignRecipient.thread_id == thread_id).first()
        if matched:
            return matched

    header_tokens = [
        tok.strip("<> ")
        for tok in f"{in_reply_to} {references_hdr}".split()
        if tok.strip("<> ")
    ]
    for token in header_tokens:
        local_id = token.split("@", 1)[0]
        matched = base_query.filter(
            (CampaignRecipient.provider_message_id == token)
            | (CampaignRecipient.provider_message_id == local_id)
        ).first()
        if matched:
            return matched

    sender_candidates = (
        base_query.filter(CampaignRecipient.email == sender_lower)
        .order_by(CampaignRecipient.sent_at.desc())
        .all()
    )
    if not sender_candidates:
        return None

    clean_subject = re.sub(r"^(?:re|fwd?):\s*", "", reply_subject, flags=re.I).strip().lower()
    if clean_subject:
        for cand in sender_candidates:
            if (cand.rendered_subject or "").strip().lower() == clean_subject:
                return cand
    return sender_candidates[0]


def _detect_bounce_candidates(
    headers_map: dict[str, str],
    sender_lower: str,
    combined_text: str,
    account_email: str,
) -> tuple[bool, list[str]]:
    """Detect whether message is a bounce DSN and extract ordered candidate emails."""
    is_dsn_sender = "mailer-daemon" in sender_lower or "postmaster" in sender_lower
    has_failed_header = bool(headers_map.get("x-failed-recipients"))
    subject_lower = headers_map.get("subject", "").lower()
    text_lower = f"{subject_lower}\n{combined_text}".lower()
    looks_like_bounce = any(
        marker in text_lower
        for marker in (
            "address not found",
            "550 5.1.1",
            "550-5.1.1",
            "550-",
            "550 ",
            "551 ",
            "552 ",
            "553 ",
            "554 ",
            "user unknown",
            "no such user",
            "does not exist",
            "recipient address rejected",
            "mailbox unavailable",
            "mailbox not found",
            "delivery status notification",
            "message not delivered",
            "undelivered mail",
            "returned mail",
            "delivery incomplete",
            "delivery has failed",
            "could not be delivered",
            "couldn't be delivered",
            "couldn't be found",
            "final-recipient:",
            "original-recipient:",
            "diagnostic-code:",
            "reporting-mta:",
            "domain name not found",
            "action: failed",
            "status: 5.",
        )
    )

    if not (is_dsn_sender or has_failed_header or looks_like_bounce):
        return False, []

    candidates: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        candidate = raw.strip().strip("<>.,;").lower()
        if (
            not candidate
            or "@" not in candidate
            or candidate == account_email
            or "mailer-daemon" in candidate
            or "postmaster" in candidate
            or candidate in seen
        ):
            return
        seen.add(candidate)
        candidates.append(candidate)

    if has_failed_header:
        for raw_addr in headers_map["x-failed-recipients"].split(","):
            _add(raw_addr)

    for final_match in FINAL_RECIPIENT_RE.findall(combined_text):
        _add(final_match)

    for match in EMAIL_EXTRACT_RE.findall(combined_text):
        _add(match)

    return True, candidates


def _detect_bounced_email(
    headers_map: dict[str, str],
    sender_lower: str,
    combined_text: str,
    account_email: str,
) -> str | None:
    is_bounce, candidates = _detect_bounce_candidates(
        headers_map, sender_lower, combined_text, account_email
    )
    return candidates[0] if is_bounce and candidates else None


def _find_matching_recipient_for_bounce(
    db: Session,
    user_id: str,
    bounced_candidates: str | list[str],
    thread_id: str,
) -> CampaignRecipient | None:
    candidates = (
        [bounced_candidates.lower()]
        if isinstance(bounced_candidates, str)
        else [c.lower() for c in bounced_candidates if c]
    )
    base_query = (
        db.query(CampaignRecipient)
        .join(CampaignRecipient.campaign)
        .filter(
            Campaign.user_id == user_id,
            CampaignRecipient.status.in_(["sent", "failed"]),
        )
    )
    if candidates:
        if thread_id:
            in_thread = (
                base_query.filter(
                    CampaignRecipient.email.in_(candidates),
                    CampaignRecipient.thread_id == thread_id,
                    CampaignRecipient.bounced_at.is_(None),
                )
                .order_by(CampaignRecipient.sent_at.desc())
                .first()
            )
            if in_thread:
                return in_thread
        unbounced = (
            base_query.filter(
                CampaignRecipient.email.in_(candidates),
                CampaignRecipient.bounced_at.is_(None),
            )
            .order_by(CampaignRecipient.sent_at.desc())
            .first()
        )
        if unbounced:
            return unbounced
        any_match = (
            base_query.filter(CampaignRecipient.email.in_(candidates))
            .order_by(CampaignRecipient.sent_at.desc())
            .first()
        )
        if any_match:
            return any_match

    if thread_id:
        return (
            base_query.filter(
                CampaignRecipient.thread_id == thread_id,
                CampaignRecipient.bounced_at.is_(None),
            )
            .order_by(CampaignRecipient.sent_at.desc())
            .first()
        )
    return None


def _extract_text_parts(payload: dict) -> str:
    """Recursively decode text/plain or delivery-status MIME parts from Gmail message JSON."""
    chunks: list[str] = []
    body = payload.get("body") or {}
    data_b64 = body.get("data")
    mime_type = str(payload.get("mimeType") or "").lower()
    if data_b64 and (
        mime_type.startswith("text/")
        or mime_type in {"message/delivery-status", "message/rfc822", "text/rfc822-headers"}
    ):
        try:
            padding = "=" * (-len(data_b64) % 4)
            decoded = base64.urlsafe_b64decode(data_b64 + padding).decode("utf-8", errors="replace")
            chunks.append(decoded)
        except Exception:
            pass

    for part in payload.get("parts", []) or []:
        chunks.append(_extract_text_parts(part))

    return "\n".join(c for c in chunks if c)


def sync_all_connected_accounts(db: Session, *, ensure_watch: bool = False) -> dict[str, int]:
    """Synchronize Gmail history (replies/bounces) across all connected accounts."""
    from datetime import timedelta

    settings = get_settings()
    accounts = db.query(GoogleAccount).filter(GoogleAccount.is_connected.is_(True)).all()
    synced = 0
    replies = 0
    bounces = 0
    threshold = _utc_now() + timedelta(hours=24)

    for account in accounts:
        scopes = account.oauth_token.scopes.split(" ") if account.oauth_token else []
        if GMAIL_READONLY_SCOPE not in scopes:
            continue

        if ensure_watch and settings.gmail_pubsub_topic:
            exp = account.watch_expiration
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp is None or exp <= threshold:
                try:
                    register_gmail_watch(db=db, account=account)
                except MailboxSyncError as exc:
                    logger.warning("Gmail watch registration failed for %s: %s", account.email, exc)

        try:
            summary = sync_mailbox_history(db=db, account=account)
            synced += 1
            replies += summary.replies_matched
            bounces += summary.bounces_matched
        except MailboxSyncError as exc:
            logger.warning("Mailbox sync failed for %s: %s", account.email, exc)

    return {"accounts_synced": synced, "replies": replies, "bounces": bounces}
