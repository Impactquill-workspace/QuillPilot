"""Phase 0 smoke tests for API health and token encryption."""

from fastapi.testclient import TestClient

from app.core.security import TokenCipher
from app.main import app


def test_health_endpoint() -> None:
    """Ensure /api/v1/health returns expected metadata."""
    client = TestClient(app)
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["version"] == "0.1.0"


def test_token_cipher_roundtrip() -> None:
    """Ensure Fernet token encryption and decryption roundtrip cleanly."""
    cipher = TokenCipher()
    secret = "ya29.test-refresh-token-value"
    encrypted = cipher.encrypt(secret)
    assert encrypted != secret
    assert cipher.decrypt(encrypted) == secret
