"""Phase 5 tests for SMTP/SES adapters, SNS bounce webhook, readiness, and privacy workflows."""

from datetime import datetime, timedelta, timezone
import json
import smtplib
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.analytics.models import EmailEvent, SuppressionEntry
from app.auth.models import OAuthLoginSession, User
from app.campaigns.models import CampaignRecipient, EmailJob
from app.campaigns.service import execute_email_job
from app.contacts.models import Contact, ContactList
from app.core.security import TokenCipher, create_signed_token
from app.database.base import Base
from app.database.session import get_db
from app.email_engine.providers.base import EmailPayload
from app.email_engine.providers.models import SendingProfile
from app.email_engine.providers.ses import sign_aws_v4_headers
from app.email_engine.providers.smtp import SMTPProviderAdapter
from app.email_engine.queue.rate_limiter import AccountRateLimiter
from app.main import app


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test_phase5.db"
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
def phase5_client(db_session: Session):
    """Provide authenticated client with user and contact list."""
    user = User(email="owner5@example.com", full_name="Phase5 User")
    db_session.add(user)
    db_session.flush()

    clist = ContactList(
        user_id=user.id,
        name="Provider Contacts",
        source_type="csv",
        source_metadata={},
    )
    db_session.add(clist)
    db_session.flush()
    db_session.add(
        Contact(
            user_id=user.id,
            contact_list_id=clist.id,
            email="lead@example.com",
            first_name="Lead",
        )
    )
    db_session.commit()

    token = create_signed_token({"sub": user.id, "email": user.email, "purpose": "app_session"})

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, {"Authorization": f"Bearer {token}"}, db_session, user, clist
    app.dependency_overrides.clear()


def test_readiness_and_request_id_header(phase5_client) -> None:
    """Verify /api/v1/ready executes DB check and middleware attaches X-Request-ID."""
    client, _, _, _, _ = phase5_client
    resp = client.get("/api/v1/ready")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"
    assert "x-request-id" in {k.lower() for k in resp.headers.keys()}


def test_smtp_adapter_success_and_error_classification() -> None:
    """Verify SMTP adapter handles success, auth failure, transient 4xx, and timeout."""
    payload = EmailPayload(
        sender_email="from@example.com",
        recipient_email="to@example.com",
        subject="SMTP Test",
        html_body="<p>Hello SMTP</p>",
    )

    mock_smtp = MagicMock()
    adapter = SMTPProviderAdapter(
        host="smtp.example.com",
        port=587,
        username="u",
        password="p",
        smtp_factory=lambda *a, **kw: mock_smtp,
    )
    ok_res = adapter.send_email(payload)
    assert ok_res.accepted is True
    assert ok_res.provider == "smtp"
    mock_smtp.starttls.assert_called_once()
    mock_smtp.login.assert_called_once_with("u", "p")
    mock_smtp.send_message.assert_called_once()

    # Auth error -> 401 non-retryable.
    bad_auth = MagicMock()
    bad_auth.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Auth failed")
    auth_res = SMTPProviderAdapter(
        host="smtp.example.com",
        username="u",
        password="bad",
        smtp_factory=lambda *a, **kw: bad_auth,
    ).send_email(payload)
    assert auth_res.accepted is False
    assert auth_res.error_code == "401"
    assert auth_res.retryable is False

    # 421 transient -> retryable=True.
    temp_fail = MagicMock()
    temp_fail.send_message.side_effect = smtplib.SMTPResponseException(421, b"Try again later")
    temp_res = SMTPProviderAdapter(
        host="smtp.example.com",
        smtp_factory=lambda *a, **kw: temp_fail,
    ).send_email(payload)
    assert temp_res.accepted is False
    assert temp_res.retryable is True

    # Timeout -> error_code='timeout', retryable=False (ambiguous).
    timeout_smtp = MagicMock()
    timeout_smtp.send_message.side_effect = TimeoutError("socket timed out")
    timeout_res = SMTPProviderAdapter(
        host="smtp.example.com",
        smtp_factory=lambda *a, **kw: timeout_smtp,
    ).send_email(payload)
    assert timeout_res.accepted is False
    assert timeout_res.error_code == "timeout"


def test_ses_sigv4_campaign_execution_and_sns_bounce(phase5_client) -> None:
    """Create SES profile, run campaign through SES adapter, and handle SNS bounce."""
    client, headers, db, user, clist = phase5_client

    # Verify SigV4 headers include expected AWS4 structure.
    sig_headers = sign_aws_v4_headers(
        method="POST",
        host="email.us-east-1.amazonaws.com",
        canonical_uri="/v2/email/outbound-emails",
        body_bytes=b"{}",
        region="us-east-1",
        service="ses",
        access_key_id="AKIAEXAMPLE123",
        secret_access_key="secret-example-key",
    )
    assert sig_headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE123/")

    # Create SES profile via API; credentials encrypted at rest & excluded from GET response.
    prof_resp = client.post(
        "/api/v1/providers/ses",
        headers=headers,
        json={
            "name": "AWS SES Prod",
            "sender_email": "outreach@verified-domain.com",
            "region": "us-east-1",
            "access_key_id": "AKIAEXAMPLE12345",
            "secret_access_key": "super-secret-aws-key",
        },
    )
    assert prof_resp.status_code == 201
    profile_id = prof_resp.json()["id"]
    assert "encrypted_credentials" not in prof_resp.json()

    db_prof = db.get(SendingProfile, profile_id)
    assert db_prof is not None
    decrypted = json.loads(TokenCipher().decrypt(db_prof.encrypted_credentials))
    assert decrypted["access_key_id"] == "AKIAEXAMPLE12345"

    # Launch campaign with provider_type="ses".
    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "SES Launch",
            "provider_type": "ses",
            "sending_profile_id": profile_id,
            "contact_list_id": clist.id,
            "subject_template": "Hello {{ first_name }}",
            "html_body_template": "<p>SES Body</p>",
            "start_now": True,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "followups": [
                {
                    "step_number": 1,
                    "delay_hours": 24,
                    "html_body_template": "<p>Followup</p>",
                }
            ],
        },
    )
    assert camp_resp.status_code == 201
    campaign_id = camp_resp.json()["id"]
    assert camp_resp.json()["provider_type"] == "ses"

    job = db.query(EmailJob).filter_by(campaign_id=campaign_id, step_number=0).first()
    assert job is not None

    mock_ses_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"MessageId": "ses-msg-999"})
        )
    )
    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:63999/0")
    with patch("app.email_engine.providers.ses.httpx.Client", return_value=mock_ses_http):
        outcome = execute_email_job(db=db, job_id=job.id, rate_limiter=limiter)
    assert outcome == "sent"

    db.expire_all()
    rec = db.query(CampaignRecipient).filter_by(campaign_id=campaign_id).first()
    assert rec is not None and rec.provider_message_id == "ses-msg-999"

    # Simulate Amazon SES SNS Bounce webhook -> suppresses email and cancels step 1 follow-up.
    sns_payload = {
        "Type": "Notification",
        "Message": json.dumps(
            {
                "eventType": "Bounce",
                "mail": {"messageId": "ses-msg-999"},
                "bounce": {"bouncedRecipients": [{"emailAddress": "lead@example.com"}]},
            }
        ),
    }
    sns_resp = client.post("/api/v1/webhooks/ses/sns", json=sns_payload)
    assert sns_resp.status_code == 200
    assert sns_resp.json()["processed_recipients"] == 1
    assert sns_resp.json()["followups_cancelled"] == 1

    db.expire_all()
    assert db.query(SuppressionEntry).filter_by(user_id=user.id, email="lead@example.com").first() is not None
    followup_job = db.query(EmailJob).filter_by(campaign_id=campaign_id, step_number=1).first()
    assert followup_job is not None and followup_job.status == "cancelled"


def test_privacy_export_retention_cleanup_and_account_deletion(phase5_client) -> None:
    """Verify data export, retention cleanup, and permanent account deletion."""
    client, headers, db, user, _ = phase5_client

    # Seed expired login session and aged email event beyond 90-day retention.
    db.add(
        OAuthLoginSession(
            status="expired",
            expires_at=datetime.now(timezone.utc) - timedelta(hours=2),
        )
    )
    db.add(
        EmailEvent(
            user_id=user.id,
            email="old@example.com",
            event_type="sent",
            occurred_at=datetime.now(timezone.utc) - timedelta(days=120),
        )
    )
    db.commit()

    export_resp = client.get("/api/v1/privacy/export", headers=headers)
    assert export_resp.status_code == 200
    export_data = export_resp.json()
    assert export_data["user"]["email"] == "owner5@example.com"
    assert len(export_data["contact_lists"]) == 1

    cleanup_resp = client.post("/api/v1/privacy/retention/cleanup", headers=headers)
    assert cleanup_resp.status_code == 200
    assert cleanup_resp.json()["deleted_login_sessions"] >= 1
    assert cleanup_resp.json()["deleted_events"] >= 1

    # Wrong confirmation must fail with 422.
    bad_del = client.request("DELETE", "/api/v1/privacy/account", headers=headers, json={"confirm": "NO"})
    assert bad_del.status_code == 422

    # Valid confirmation deletes user & records.
    del_resp = client.request(
        "DELETE",
        "/api/v1/privacy/account",
        headers=headers,
        json={"confirm": "DELETE_MY_ACCOUNT"},
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert db.get(User, user.id) is None
