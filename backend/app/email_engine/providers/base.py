"""Abstract provider adapter contract for email sending."""

from dataclasses import dataclass, field
from typing import Mapping, Protocol


@dataclass(frozen=True)
class EmailAttachment:
    """Binary email attachment payload."""

    filename: str
    content_type: str
    content_bytes: bytes


@dataclass(frozen=True)
class EmailPayload:
    """Normalized per-recipient email message ready for provider dispatch."""

    sender_email: str
    recipient_email: str
    subject: str
    html_body: str
    sender_name: str | None = None
    text_body: str | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    attachments: tuple[EmailAttachment, ...] = ()
    thread_id: str | None = None
    idempotency_key: str = ""


@dataclass(frozen=True)
class ProviderSendResult:
    """Normalized provider response after attempting dispatch."""

    accepted: bool
    provider: str
    provider_message_id: str | None = None
    thread_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False


class EmailProviderAdapter(Protocol):
    """Contract implemented by Gmail API, SMTP, and ESP adapters."""

    provider_name: str

    def send_email(self, payload: EmailPayload) -> ProviderSendResult:
        """Send a single personalized email and return normalized status."""
        ...
