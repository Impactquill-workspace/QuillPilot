"""SMTP email sending adapter implementing EmailProviderAdapter."""

from email.utils import make_msgid
import smtplib
import socket
from typing import Callable

from app.email_engine.providers.base import EmailPayload, ProviderSendResult
from app.email_engine.providers.mime import build_email_message


class SMTPProviderAdapter:
    """Sends individual emails over standard SMTP (STARTTLS or SSL)."""

    provider_name = "smtp"

    def __init__(
        self,
        *,
        host: str,
        port: int = 587,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        use_ssl: bool = False,
        timeout_seconds: float = 20.0,
        smtp_factory: Callable[..., smtplib.SMTP] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.use_tls = use_tls
        self.use_ssl = use_ssl
        self.timeout_seconds = timeout_seconds
        self._smtp_factory = smtp_factory

    def send_email(self, payload: EmailPayload) -> ProviderSendResult:
        """Build MIME message and transmit via SMTP."""
        message = build_email_message(payload)
        message_id = message.get("Message-ID") or make_msgid()
        if "Message-ID" not in message:
            message["Message-ID"] = message_id

        try:
            client = self._connect()
            try:
                if not self.use_ssl and self.use_tls:
                    client.starttls()
                if self.username:
                    client.login(self.username, self.password)
                client.send_message(message)
            finally:
                try:
                    client.quit()
                except Exception:
                    pass
            return ProviderSendResult(
                accepted=True,
                provider=self.provider_name,
                provider_message_id=message_id,
            )
        except smtplib.SMTPAuthenticationError as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="401",
                error_message=f"SMTP authentication failed: {exc}",
                retryable=False,
            )
        except smtplib.SMTPResponseException as exc:
            code_int = int(exc.smtp_code or 500)
            retryable = 400 <= code_int < 500
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code=str(code_int),
                error_message=f"SMTP error {code_int}: {exc.smtp_error}",
                retryable=retryable,
            )
        except (TimeoutError, socket.timeout) as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="timeout",
                error_message=f"SMTP timed out: {exc}",
                retryable=False,
            )
        except (smtplib.SMTPException, OSError) as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="network_error",
                error_message=f"SMTP transport error: {exc}",
                retryable=True,
            )

    def _connect(self) -> smtplib.SMTP:
        if self._smtp_factory is not None:
            return self._smtp_factory(self.host, self.port, timeout=self.timeout_seconds)
        if self.use_ssl:
            return smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout_seconds)
        return smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds)
