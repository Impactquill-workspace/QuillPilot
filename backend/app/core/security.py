"""Cryptographic helpers for OAuth token storage and signed session/state tokens."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class TokenCipher:
    """Symmetric Fernet cipher for encrypting and decrypting OAuth tokens."""

    def __init__(self, raw_key: str | None = None) -> None:
        settings = get_settings()
        key_source = raw_key or settings.token_encryption_key
        if key_source:
            key_bytes = key_source.encode("utf-8")
        else:
            # Deterministic dev fallback derived from secret_key; production must set TOKEN_ENCRYPTION_KEY.
            if settings.app_env == "production":
                raise ValueError("TOKEN_ENCRYPTION_KEY must be configured in production.")
            digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
            key_bytes = base64.urlsafe_b64encode(digest)
        self._fernet = Fernet(key_bytes)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt plaintext string into a UTF-8 Fernet token."""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a Fernet token back to plaintext."""
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Invalid or corrupted encrypted token.") from exc


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_signed_token(
    payload: dict[str, Any],
    expires_in_seconds: int = 86400,
    secret_key: str | None = None,
) -> str:
    """Create a compact HMAC-SHA256 signed token with an expiration timestamp."""
    secret = (secret_key or get_settings().secret_key).encode("utf-8")
    now = datetime.now(timezone.utc)
    claims = {
        **payload,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in_seconds)).timestamp()),
    }
    body_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret, body_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{body_b64}.{_b64url_encode(sig)}"


def verify_signed_token(token: str, secret_key: str | None = None) -> dict[str, Any]:
    """Verify an HMAC-SHA256 signed token and check expiration."""
    secret = (secret_key or get_settings().secret_key).encode("utf-8")
    parts = token.split(".")
    if len(parts) != 2:
        raise ValueError("Malformed token format.")

    body_b64, sig_b64 = parts
    expected_sig = hmac.new(secret, body_b64.encode("ascii"), hashlib.sha256).digest()
    expected_sig_b64 = _b64url_encode(expected_sig)

    if not hmac.compare_digest(expected_sig_b64, sig_b64):
        raise ValueError("Invalid token signature.")

    try:
        claims = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Malformed token payload.") from exc

    exp = claims.get("exp")
    if not isinstance(exp, int) or datetime.now(timezone.utc).timestamp() > exp:
        raise ValueError("Token has expired.")

    return claims
