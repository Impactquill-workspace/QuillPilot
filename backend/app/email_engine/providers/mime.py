"""Shared RFC 2822 MIME message builder for all email sending providers."""

import base64
from email.message import EmailMessage
from email.utils import formataddr

from app.email_engine.providers.base import EmailPayload


def build_email_message(payload: EmailPayload) -> EmailMessage:
    """Build a multipart EmailMessage with text, HTML, headers, and attachments."""
    message = EmailMessage()
    clean_sender_name = (payload.sender_name or "").replace("\r", "").replace("\n", "").strip()
    message["From"] = (
        formataddr((clean_sender_name, payload.sender_email))
        if clean_sender_name
        else payload.sender_email
    )
    message["To"] = payload.recipient_email
    message["Subject"] = payload.subject

    for header_name, header_value in payload.headers.items():
        if header_name.lower() not in {"from", "to", "subject"}:
            message[header_name] = header_value

    text_fallback = payload.text_body or "Please view this email in an HTML-compatible client."
    message.set_content(text_fallback)
    message.add_alternative(payload.html_body, subtype="html")

    for attachment in payload.attachments:
        if "/" in attachment.content_type:
            maintype, subtype = attachment.content_type.split("/", 1)
        else:
            maintype, subtype = "application", "octet-stream"
        safe_filename = attachment.filename.replace("\r", "").replace("\n", "")
        message.add_attachment(
            attachment.content_bytes,
            maintype=maintype,
            subtype=subtype,
            filename=safe_filename,
        )

    return message


def build_raw_mime_b64url(payload: EmailPayload) -> str:
    """Encode MIME message as Base64URL string (Gmail API format)."""
    return base64.urlsafe_b64encode(build_email_message(payload).as_bytes()).decode("ascii")


def build_raw_mime_b64(payload: EmailPayload) -> str:
    """Encode MIME message as standard Base64 string (Amazon SES v2 Raw format)."""
    return base64.b64encode(build_email_message(payload).as_bytes()).decode("ascii")
