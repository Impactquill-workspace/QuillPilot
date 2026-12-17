"""Amazon SES v2 REST email adapter with AWS Signature V4 signing."""

from datetime import datetime, timezone
import hashlib
import hmac
import json

import httpx

from app.email_engine.providers.base import EmailPayload, ProviderSendResult
from app.email_engine.providers.mime import build_raw_mime_b64


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_aws_v4_headers(
    *,
    method: str,
    host: str,
    canonical_uri: str,
    body_bytes: bytes,
    region: str,
    service: str,
    access_key_id: str,
    secret_access_key: str,
    now: datetime | None = None,
) -> dict[str, str]:
    """Generate AWS Signature Version 4 authorization headers."""
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    amz_date = ts.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = ts.strftime("%Y%m%d")

    payload_hash = hashlib.sha256(body_bytes).hexdigest()
    canonical_headers = (
        f"content-type:application/json\n"
        f"host:{host}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "content-type;host;x-amz-date"
    canonical_request = (
        f"{method}\n{canonical_uri}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    )

    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = (
        f"AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )

    k_date = _hmac_sha256(f"AWS4{secret_access_key}".encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Content-Type": "application/json",
        "Host": host,
        "X-Amz-Date": amz_date,
        "Authorization": authorization,
    }


class SESProviderAdapter:
    """Sends individual raw MIME emails through Amazon SES v2 outbound-emails API."""

    provider_name = "ses"

    def __init__(
        self,
        *,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        configuration_set: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.region = region
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.configuration_set = configuration_set
        self._http_client = http_client

    def send_email(self, payload: EmailPayload) -> ProviderSendResult:
        """Send raw MIME message via Amazon SES v2 API."""
        host = f"email.{self.region}.amazonaws.com"
        canonical_uri = "/v2/email/outbound-emails"
        url = f"https://{host}{canonical_uri}"

        body_dict: dict[str, object] = {
            "FromEmailAddress": payload.sender_email,
            "Destination": {"ToAddresses": [payload.recipient_email]},
            "Content": {"Raw": {"Data": build_raw_mime_b64(payload)}},
        }
        if self.configuration_set:
            body_dict["ConfigurationSetName"] = self.configuration_set

        body_bytes = json.dumps(body_dict, separators=(",", ":")).encode("utf-8")
        headers = sign_aws_v4_headers(
            method="POST",
            host=host,
            canonical_uri=canonical_uri,
            body_bytes=body_bytes,
            region=self.region,
            service="ses",
            access_key_id=self.access_key_id,
            secret_access_key=self.secret_access_key,
        )

        close_client = self._http_client is None
        client = self._http_client or httpx.Client(timeout=20.0)
        try:
            response = client.post(url, headers=headers, content=body_bytes)
        except httpx.TimeoutException as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="timeout",
                error_message=f"Amazon SES request timed out: {exc}",
                retryable=False,
            )
        except httpx.HTTPError as exc:
            return ProviderSendResult(
                accepted=False,
                provider=self.provider_name,
                error_code="network_error",
                error_message=f"Amazon SES network error: {exc}",
                retryable=True,
            )
        finally:
            if close_client:
                client.close()

        if 200 <= response.status_code < 300:
            data = response.json()
            return ProviderSendResult(
                accepted=True,
                provider=self.provider_name,
                provider_message_id=data.get("MessageId"),
            )

        retryable = response.status_code == 429 or response.status_code >= 500
        return ProviderSendResult(
            accepted=False,
            provider=self.provider_name,
            error_code=str(response.status_code),
            error_message=response.text or f"SES HTTP {response.status_code}",
            retryable=retryable,
        )
