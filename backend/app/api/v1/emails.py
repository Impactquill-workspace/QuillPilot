"""Email test-send endpoints for Phase 1 verification."""

import base64
import binascii
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.models import GoogleAccount, User
from app.auth.service import GoogleOAuthService, OAuthConfigurationError, OAuthFlowError
from app.contacts.models import Contact, ContactList
from app.database.session import get_db
from app.email_engine.providers.base import EmailAttachment, EmailPayload
from app.email_engine.providers.gmail import GmailProviderAdapter
from app.templates.renderer import TemplateRenderError, render_for_contact

router = APIRouter(prefix="/emails", tags=["emails"])

MAX_TOTAL_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB


class AttachmentPayload(BaseModel):
    """Base64-encoded email attachment."""

    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", min_length=3, max_length=120)
    content_base64: str = Field(min_length=1)


class TestSendRequest(BaseModel):
    """Payload for sending or drafting a test email (with optional merge personalization)."""

    google_account_id: str | None = None
    contact_list_id: str | None = None
    to_email: EmailStr
    subject: str = Field(min_length=1, max_length=998)
    html_body: str = Field(min_length=1)
    text_body: str | None = None
    reply_to: str | None = Field(default=None, max_length=320)
    action_mode: Literal["send", "draft"] = "send"
    attachments: list[AttachmentPayload] = Field(default_factory=list, max_length=10)


class TestSendResponse(BaseModel):
    """Result of a Gmail API test send request."""

    accepted: bool
    provider: str
    sender_email: str
    provider_message_id: str | None = None
    thread_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


def get_oauth_service() -> GoogleOAuthService:
    """Dependency factory for GoogleOAuthService."""
    return GoogleOAuthService()


@router.post("/test-send", response_model=TestSendResponse)
def send_test_email(
    payload: TestSendRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> TestSendResponse:
    """Send a single test email using the user's connected Gmail account."""
    query = (
        db.query(GoogleAccount)
        .filter(
            GoogleAccount.user_id == current_user.id,
            GoogleAccount.is_connected.is_(True),
        )
        .order_by(GoogleAccount.created_at.asc())
    )
    if payload.google_account_id:
        query = query.filter(GoogleAccount.id == payload.google_account_id)

    account = query.first()
    if not account:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No connected Google account found. Please connect your Gmail account first.",
        )

    try:
        access_token = oauth_service.get_valid_access_token(db=db, account=account)
    except (OAuthConfigurationError, OAuthFlowError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    decoded_attachments: list[EmailAttachment] = []
    total_size = 0
    for item in payload.attachments:
        try:
            raw_bytes = base64.b64decode(item.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid base64 content for attachment '{item.filename}'.",
            ) from exc
        total_size += len(raw_bytes)
        if total_size > MAX_TOTAL_ATTACHMENT_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Total attachment size exceeds 10 MB limit.",
            )
        decoded_attachments.append(
            EmailAttachment(
                filename=item.filename,
                content_type=item.content_type,
                content_bytes=raw_bytes,
            )
        )

    final_subject = payload.subject
    final_html = payload.html_body
    final_text = payload.text_body
    if payload.contact_list_id:
        clist = (
            db.query(ContactList)
            .filter(
                ContactList.id == payload.contact_list_id,
                ContactList.user_id == current_user.id,
            )
            .first()
        )
        if clist:
            contact = (
                db.query(Contact)
                .filter(
                    Contact.contact_list_id == clist.id,
                    Contact.email == str(payload.to_email).strip().lower(),
                )
                .first()
            )
            if not contact:
                contact = Contact(
                    user_id=current_user.id,
                    contact_list_id=clist.id,
                    email=str(payload.to_email).strip().lower(),
                )
            try:
                rendered = render_for_contact(final_subject, final_html, contact, final_text)
                final_subject = rendered.subject
                final_html = rendered.html_body
                final_text = rendered.text_body
            except TemplateRenderError:
                pass

    headers = {"Reply-To": payload.reply_to.strip()} if payload.reply_to and payload.reply_to.strip() else {}
    email_payload = EmailPayload(
        sender_email=account.email,
        sender_name=account.display_name or current_user.full_name,
        recipient_email=str(payload.to_email),
        subject=final_subject,
        html_body=final_html,
        text_body=final_text,
        headers=headers,
        attachments=tuple(decoded_attachments),
    )

    adapter = GmailProviderAdapter(access_token=access_token)
    result = (
        adapter.create_draft(email_payload)
        if payload.action_mode == "draft"
        else adapter.send_email(email_payload)
    )

    # On 401 from Gmail API, attempt one automatic refresh and retry.
    if not result.accepted and result.error_code == "401":
        try:
            refreshed_token = oauth_service.get_valid_access_token(
                db=db, account=account, force_refresh=True
            )
            refreshed_adapter = GmailProviderAdapter(access_token=refreshed_token)
            result = (
                refreshed_adapter.create_draft(email_payload)
                if payload.action_mode == "draft"
                else refreshed_adapter.send_email(email_payload)
            )
        except (OAuthConfigurationError, OAuthFlowError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc

    if not result.accepted:
        http_status = (
            status.HTTP_403_FORBIDDEN
            if result.error_code == "403"
            else status.HTTP_502_BAD_GATEWAY
        )
        raise HTTPException(
            status_code=http_status,
            detail=result.error_message or "Gmail API rejected the send request.",
        )

    return TestSendResponse(
        accepted=result.accepted,
        provider=result.provider,
        sender_email=account.email,
        provider_message_id=result.provider_message_id,
        thread_id=result.thread_id,
        error_code=result.error_code,
        error_message=result.error_message,
    )
