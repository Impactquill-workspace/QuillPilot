"""Google Cloud Pub/Sub and Amazon SES SNS webhook endpoints."""

import base64
from datetime import datetime, timezone
import hmac
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.models import GoogleAccount
from app.campaigns.models import CampaignRecipient
from app.core.config import get_settings
from app.database.session import get_db
from app.email_engine.mailbox_sync import MailboxSyncError, sync_mailbox_history
from app.email_engine.tracking.service import (
    add_to_suppression_list,
    cancel_pending_followups_for_recipient,
    record_email_event,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


class PubSubMessage(BaseModel):
    """Envelope of a Google Cloud Pub/Sub push message."""

    data: str | None = None
    messageId: str | None = None


class PubSubPushEnvelope(BaseModel):
    """Push payload sent by Google Cloud Pub/Sub."""

    message: PubSubMessage
    subscription: str | None = None


@router.post("/gmail/pubsub")
def gmail_pubsub_push(
    envelope: PubSubPushEnvelope,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Receive Gmail push notification and synchronize mailbox replies/bounces."""
    settings = get_settings()
    expected = settings.gmail_pubsub_verification_token
    if expected:
        if not token or not hmac.compare_digest(token, expected):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid Pub/Sub verification token.",
            )

    if not envelope.message.data:
        return {"status": "ignored", "reason": "empty_data"}

    try:
        raw_b64 = envelope.message.data
        padding = "=" * (-len(raw_b64) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(raw_b64 + padding).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Malformed Pub/Sub base64 payload: {exc}",
        ) from exc

    email_address = str(decoded.get("emailAddress") or "").lower().strip()
    if not email_address:
        return {"status": "ignored", "reason": "missing_email_address"}

    account = (
        db.query(GoogleAccount)
        .filter(
            GoogleAccount.email == email_address,
            GoogleAccount.is_connected.is_(True),
        )
        .first()
    )
    if not account:
        return {"status": "ignored", "reason": "account_not_connected"}

    try:
        summary = sync_mailbox_history(db=db, account=account)
    except MailboxSyncError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return {
        "status": "synced",
        "email": email_address,
        "messages_inspected": summary.messages_inspected,
        "replies_matched": summary.replies_matched,
        "bounces_matched": summary.bounces_matched,
        "followups_cancelled": summary.followups_cancelled,
        "last_history_id": summary.last_history_id,
    }


@router.post("/ses/sns")
async def ses_sns_webhook(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Handle Amazon SES bounce and complaint notifications delivered via SNS."""
    try:
        raw_body = await request.json()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid JSON payload: {exc}",
        ) from exc

    msg_type = str(raw_body.get("Type") or "")
    if msg_type == "SubscriptionConfirmation":
        return {"status": "confirmation_received", "subscribe_url": raw_body.get("SubscribeURL")}

    event_payload = raw_body
    if "Message" in raw_body and isinstance(raw_body["Message"], str):
        try:
            event_payload = json.loads(raw_body["Message"])
        except ValueError:
            return {"status": "ignored", "reason": "non_json_message"}

    notification_type = str(
        event_payload.get("eventType") or event_payload.get("notificationType") or ""
    )
    mail_info = event_payload.get("mail") or {}
    provider_msg_id = mail_info.get("messageId")

    emails_to_suppress: list[str] = []
    reason = "bounce"
    if notification_type == "Bounce":
        bounce_obj = event_payload.get("bounce") or {}
        emails_to_suppress = [
            str(r.get("emailAddress") or "").lower().strip()
            for r in bounce_obj.get("bouncedRecipients", [])
            if r.get("emailAddress")
        ]
        reason = "bounce"
    elif notification_type == "Complaint":
        comp_obj = event_payload.get("complaint") or {}
        emails_to_suppress = [
            str(r.get("emailAddress") or "").lower().strip()
            for r in comp_obj.get("complainedRecipients", [])
            if r.get("emailAddress")
        ]
        reason = "bounce"
    else:
        return {"status": "ignored", "notification_type": notification_type}

    processed = 0
    cancelled_followups = 0
    now = datetime.now(timezone.utc)

    for email_addr in emails_to_suppress:
        recipient = None
        if provider_msg_id:
            recipient = (
                db.query(CampaignRecipient)
                .filter(
                    CampaignRecipient.provider_message_id == str(provider_msg_id),
                    CampaignRecipient.email == email_addr,
                )
                .first()
            )
        if not recipient:
            recipient = (
                db.query(CampaignRecipient)
                .filter(CampaignRecipient.email == email_addr, CampaignRecipient.status == "sent")
                .order_by(CampaignRecipient.sent_at.desc())
                .first()
            )
        if not recipient:
            continue

        if recipient.bounced_at is None:
            recipient.bounced_at = now
        cancelled_followups += cancel_pending_followups_for_recipient(db, recipient.id, reason="bounce")
        add_to_suppression_list(
            db,
            user_id=recipient.campaign.user_id,
            email=email_addr,
            reason=reason,
            source=f"ses_{notification_type.lower()}",
        )
        record_email_event(
            db,
            user_id=recipient.campaign.user_id,
            campaign_id=recipient.campaign_id,
            campaign_recipient_id=recipient.id,
            email=email_addr,
            event_type="bounce",
            provider_message_id=str(provider_msg_id) if provider_msg_id else None,
            event_metadata={"ses_event": notification_type},
        )
        processed += 1

    db.commit()
    return {
        "status": "processed",
        "notification_type": notification_type,
        "processed_recipients": processed,
        "followups_cancelled": cancelled_followups,
    }
