"""Phase 1 tests for Google OAuth flow, encrypted token storage, disconnect, and Gmail send."""

import base64
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import GoogleAccount, OAuthToken, User
from app.auth.service import GoogleOAuthService
from app.core.security import TokenCipher, create_signed_token, verify_signed_token
from app.database.base import Base
from app.database.session import get_db
from app.email_engine.providers.base import EmailPayload
from app.email_engine.providers.gmail import GmailProviderAdapter, build_raw_mime_message
from app.main import app


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test_phase1.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session, monkeypatch):
    """Provide a FastAPI TestClient wired to the isolated test DB."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")

    from app.core.config import get_settings

    get_settings.cache_clear()

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_signed_token_roundtrip_and_tamper() -> None:
    """Signed tokens verify cleanly and reject tampered payloads."""
    token = create_signed_token({"sub": "user-1", "purpose": "app_session"}, expires_in_seconds=60)
    claims = verify_signed_token(token)
    assert claims["sub"] == "user-1"

    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    with pytest.raises(ValueError):
        verify_signed_token(tampered)


def test_build_raw_mime_message() -> None:
    """MIME builder outputs valid Base64URL RFC 2822 message."""
    encoded = build_raw_mime_message(
        EmailPayload(
            sender_email="sender@example.com",
            recipient_email="recipient@example.com",
            subject="Hello Test",
            html_body="<p>Hi there</p>",
            text_body="Hi there",
        )
    )
    padding = "=" * (-len(encoded) % 4)
    raw = base64.urlsafe_b64decode(encoded + padding)
    parsed = message_from_bytes(raw)
    assert parsed["From"] == "sender@example.com"
    assert parsed["To"] == "recipient@example.com"
    assert parsed["Subject"] == "Hello Test"


def test_oauth_init_callback_poll_and_disconnect(client: TestClient, db_session: Session) -> None:
    """Full OAuth init -> callback -> poll -> /me -> disconnect lifecycle."""
    init_resp = client.post("/api/v1/auth/google/init")
    assert init_resp.status_code == 200
    init_data = init_resp.json()
    login_id = init_data["login_id"]
    assert "accounts.google.com/o/oauth2/v2/auth" in init_data["auth_url"]

    # Extract state from returned auth_url
    state = init_data["auth_url"].split("state=")[1].split("&")[0]
    from urllib.parse import unquote

    state = unquote(state)

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://oauth2.googleapis.com/token":
            return httpx.Response(
                200,
                json={
                    "access_token": "ya29.mock-access",
                    "refresh_token": "1//mock-refresh",
                    "expires_in": 3600,
                    "scope": "openid email profile https://www.googleapis.com/auth/gmail.send",
                },
            )
        if str(request.url) == "https://openidconnect.googleapis.com/v1/userinfo":
            return httpx.Response(
                200,
                json={
                    "sub": "google-sub-123",
                    "email": "Alice@example.com",
                    "name": "Alice Sender",
                },
            )
        if str(request.url).startswith("https://oauth2.googleapis.com/revoke"):
            return httpx.Response(200, json={})
        return httpx.Response(404)

    mock_client = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    service = GoogleOAuthService()
    user, account = service.handle_callback(
        db=db_session,
        code="auth-code-xyz",
        state=state,
        http_client=mock_client,
    )
    assert user.email == "alice@example.com"
    assert account.is_connected is True

    # Verify stored token is encrypted at rest.
    token_row = db_session.query(OAuthToken).filter_by(google_account_id=account.id).first()
    assert token_row is not None
    assert token_row.encrypted_access_token != "ya29.mock-access"
    assert TokenCipher().decrypt(token_row.encrypted_access_token) == "ya29.mock-access"

    # Poll completes and issues app session token once.
    poll_resp = client.get(f"/api/v1/auth/google/poll/{login_id}")
    assert poll_resp.status_code == 200
    poll_data = poll_resp.json()
    assert poll_data["status"] == "completed"
    app_token = poll_data["access_token"]
    assert app_token

    # Second poll should no longer expose one-time token.
    second_poll = client.get(f"/api/v1/auth/google/poll/{login_id}").json()
    assert second_poll["access_token"] is None

    # /me returns user & connected account.
    me_resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {app_token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["google_accounts"][0]["email"] == "alice@example.com"

    # Disconnect revokes and deletes stored token.
    with patch("app.auth.service.httpx.Client", return_value=mock_client):
        disc_resp = client.post(
            "/api/v1/auth/google/disconnect",
            headers={"Authorization": f"Bearer {app_token}"},
            json={"google_account_id": account.id},
        )
    assert disc_resp.status_code == 200
    assert disc_resp.json()["disconnected"] is True
    db_session.expire_all()
    refreshed_account = db_session.get(GoogleAccount, account.id)
    assert refreshed_account is not None
    assert refreshed_account.is_connected is False
    assert db_session.query(OAuthToken).filter_by(google_account_id=account.id).first() is None


def test_gmail_send_test_email_endpoint(client: TestClient, db_session: Session) -> None:
    """Authenticated user can send a test email through GmailProviderAdapter."""
    user = User(email="sender@example.com", full_name="Sender")
    db_session.add(user)
    db_session.flush()

    account = GoogleAccount(
        user_id=user.id,
        google_subject="sub-send-1",
        email="sender@example.com",
        is_connected=True,
    )
    db_session.add(account)
    db_session.flush()

    cipher = TokenCipher()
    db_session.add(
        OAuthToken(
            google_account_id=account.id,
            encrypted_access_token=cipher.encrypt("ya29.valid-token"),
            encrypted_refresh_token=cipher.encrypt("1//valid-refresh"),
            scopes="https://www.googleapis.com/auth/gmail.send",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    db_session.commit()

    app_token = create_signed_token(
        {"sub": user.id, "email": user.email, "purpose": "app_session"}
    )

    def _mock_gmail_send(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer ya29.valid-token"
        return httpx.Response(200, json={"id": "msg-123", "threadId": "thr-456"})

    mock_http = httpx.Client(transport=httpx.MockTransport(_mock_gmail_send))
    with patch(
        "app.api.v1.emails.GmailProviderAdapter",
        side_effect=lambda access_token: GmailProviderAdapter(
            access_token=access_token, http_client=mock_http
        ),
    ):
        resp = client.post(
            "/api/v1/emails/test-send",
            headers={"Authorization": f"Bearer {app_token}"},
            json={
                "google_account_id": account.id,
                "to_email": "target@example.com",
                "subject": "Phase 1 Test",
                "html_body": "<p>Hello!</p>",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["accepted"] is True
    assert body["provider_message_id"] == "msg-123"
    assert body["thread_id"] == "thr-456"
