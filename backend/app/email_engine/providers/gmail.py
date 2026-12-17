"""Gmail API email sending and draft creation adapter."""

import httpx

from app.email_engine.providers.base import EmailPayload, ProviderSendResult
from app.email_engine.providers.mime import build_raw_mime_b64url

GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
GMAIL_DRAFTS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"


def build_raw_mime_message(payload: EmailPayload) -> str:
    """Construct a Base64URL-encoded RFC 2822 MIME message for Gmail API."""
    return build_raw_mime_b64url(payload)


class GmailProviderAdapter:
    """Sends emails or creates Gmail drafts through the authenticated user's Gmail API."""

    provider_name = "gmail"

    def __init__(self, access_token: str, http_client: httpx.Client | None = None) -> None:
        self._access_token = access_token
        self._http_client = http_client

    def send_email(self, payload: EmailPayload) -> ProviderSendResult:
        """Send a single MIME message via Gmail users.messages.send."""
        raw_mime = build_raw_mime_message(payload)
        request_body: dict[str, object] = {"raw": raw_mime}
        if payload.thread_id:
            request_body["threadId"] = payload.thread_id
        return self._post_gmail_payload(GMAIL_SEND_URL, request_body)

    def create_draft(self, payload: EmailPayload) -> ProviderSendResult:
        """Create a personalized draft in the user's Gmail Drafts folder."""
        raw_mime = build_raw_mime_message(payload)
        message_obj: dict[str, object] = {"raw": raw_mime}
        if payload.thread_id:
            message_obj["threadId"] = payload.thread_id
        return self._post_gmail_payload(GMAIL_DRAFTS_URL, {"message": message_obj})

    def _post_gmail_payload(self, url: str, body: dict[str, object]) -> ProviderSendResult:
        close_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=20.0)
        try:
            response = client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self._access_token}",
                    "Content-Type": "application/json",
                },
                json=body,
            )
        except httpx.TimeoutException as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="timeout",
                error_message=f"Gmail API request timed out: {exc}",
                retryable=False,
            )
        except httpx.HTTPError as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="network_error",
                error_message=f"Gmail API network error: {exc}",
                retryable=True,
            )
        finally:
            if close_client:
                client.close()

        if 200 <= response.status_code < 300:
            data = response.json()
            msg_obj = data.get("message") if isinstance(data.get("message"), dict) else data
            return ProviderSendResult(
                accepted=True,
                provider=self.provider_name,
                provider_message_id=msg_obj.get("id") or data.get("id"),
                thread_id=msg_obj.get("threadId"),
            )

        error_detail = _extract_gmail_error(response)
        retryable = response.status_code == 429 or response.status_code >= 500
        return ProviderSendResult(
            accepted=False,
            provider=self.provider_name,
            error_code=str(response.status_code),
            error_message=error_detail,
            retryable=retryable,
        )


def _extract_gmail_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
        err = payload.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or response.text)
    except Exception:
        pass
    return response.text or f"HTTP {response.status_code}"
