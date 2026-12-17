"""Phase 3 tests for campaign lifecycle, idempotency, rate limiting, retries, and scheduling."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import GoogleAccount, OAuthToken, User
from app.campaigns.models import AuditLog, Campaign, EmailJob
from app.campaigns.service import activate_due_scheduled_campaigns, execute_email_job
from app.contacts.models import Contact, ContactList
from app.core.security import TokenCipher, create_signed_token
from app.database.base import Base
from app.database.session import get_db
from app.email_engine.providers.gmail import GmailProviderAdapter
from app.email_engine.queue.rate_limiter import AccountRateLimiter
from app.main import app


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test_phase3.db"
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
def setup_data(db_session: Session):
    """Seed user, connected GoogleAccount, and a 2-contact ContactList."""
    user = User(email="sender@example.com", full_name="Campaign Owner")
    db_session.add(user)
    db_session.flush()

    account = GoogleAccount(
        user_id=user.id,
        google_subject="sub-phase3",
        email="sender@example.com",
        is_connected=True,
    )
    db_session.add(account)
    db_session.flush()

    cipher = TokenCipher()
    db_session.add(
        OAuthToken(
            google_account_id=account.id,
            encrypted_access_token=cipher.encrypt("ya29.campaign-token"),
            encrypted_refresh_token=cipher.encrypt("1//campaign-refresh"),
            scopes="https://www.googleapis.com/auth/gmail.send",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )

    contact_list = ContactList(
        user_id=user.id,
        name="Phase 3 Prospects",
        source_type="csv",
        source_metadata={},
    )
    db_session.add(contact_list)
    db_session.flush()

    db_session.add_all(
        [
            Contact(
                user_id=user.id,
                contact_list_id=contact_list.id,
                email="one@example.com",
                first_name="One",
                company="Alpha",
            ),
            Contact(
                user_id=user.id,
                contact_list_id=contact_list.id,
                email="two@example.com",
                first_name="Two",
                company="Beta",
            ),
        ]
    )
    db_session.commit()

    token = create_signed_token({"sub": user.id, "email": user.email, "purpose": "app_session"})

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, {"Authorization": f"Bearer {token}"}, db_session, account, contact_list
    app.dependency_overrides.clear()


def test_campaign_lifecycle_pause_resume_cancel_and_idempotency(setup_data) -> None:
    """Create, pause, resume, idempotently execute jobs, and complete campaign."""
    client, headers, db, _, contact_list = setup_data

    create_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Spring Launch",
            "contact_list_id": contact_list.id,
            "subject_template": "Hi {{ first_name }}",
            "html_body_template": "<p>Welcome {{ company }}</p>",
            "start_now": True,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
        },
    )
    assert create_resp.status_code == 201
    camp = create_resp.json()
    campaign_id = camp["id"]
    assert camp["status"] == "running"
    assert camp["stats"]["total_recipients"] == 2
    assert camp["stats"]["queued"] == 2

    # Pause campaign; job execution must skip while paused.
    pause_resp = client.post(f"/api/v1/campaigns/{campaign_id}/pause", headers=headers)
    assert pause_resp.status_code == 200
    assert pause_resp.json()["campaign"]["status"] == "paused"

    jobs = db.query(EmailJob).filter_by(campaign_id=campaign_id).order_by(EmailJob.created_at.asc()).all()
    assert len(jobs) == 2
    assert execute_email_job(db=db, job_id=jobs[0].id) == "skipped_campaign_not_running"

    # Resume and execute jobs with a mock Gmail adapter.
    resume_resp = client.post(f"/api/v1/campaigns/{campaign_id}/resume", headers=headers)
    assert resume_resp.status_code == 200
    assert resume_resp.json()["campaign"]["status"] == "running"

    send_calls = []

    def _mock_gmail(request: httpx.Request) -> httpx.Response:
        send_calls.append(str(request.url))
        return httpx.Response(200, json={"id": f"msg-{len(send_calls)}", "threadId": "thr-1"})

    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:63999/0")
    provider_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(transport=httpx.MockTransport(_mock_gmail)),
    )

    assert execute_email_job(db=db, job_id=jobs[0].id, rate_limiter=limiter, provider_factory=provider_factory) == "sent"
    # Second execution of same job_id MUST be skipped (idempotency).
    assert execute_email_job(db=db, job_id=jobs[0].id, rate_limiter=limiter, provider_factory=provider_factory) == "skipped_already_sent"
    assert len(send_calls) == 1

    # Complete second job -> campaign auto-transitions to completed.
    assert execute_email_job(db=db, job_id=jobs[1].id, rate_limiter=limiter, provider_factory=provider_factory) == "sent"

    detail = client.get(f"/api/v1/campaigns/{campaign_id}", headers=headers).json()
    assert detail["campaign"]["status"] == "completed"
    assert detail["campaign"]["stats"]["sent"] == 2
    assert db.query(AuditLog).filter_by(entity_id=campaign_id).count() >= 3


def test_retry_failed_ambiguous_timeout_and_daily_rate_limit(setup_data) -> None:
    """Verify 403 fail + retry-failed, timeout -> ambiguous, and daily cap rate limiting."""
    client, headers, db, _, contact_list = setup_data

    create_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Failure & Rate Limit Test",
            "contact_list_id": contact_list.id,
            "subject_template": "Hi {{ first_name }}",
            "html_body_template": "<p>Test</p>",
            "start_now": True,
            "daily_limit": 1,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "max_retries": 0,
        },
    )
    campaign_id = create_resp.json()["id"]
    jobs = db.query(EmailJob).filter_by(campaign_id=campaign_id).order_by(EmailJob.created_at.asc()).all()
    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:63999/0")

    # 1. Job 0 fails with 403 -> terminal 'failed'.
    fail_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(403, json={"error": {"message": "Permission denied"}})
            )
        ),
    )
    assert execute_email_job(db=db, job_id=jobs[0].id, rate_limiter=limiter, provider_factory=fail_factory) == "failed"

    # 2. Job 1 times out -> marked 'ambiguous' (never blind-retried).
    def _timeout_transport(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out after provider accept", request=req)

    timeout_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(transport=httpx.MockTransport(_timeout_transport)),
    )
    assert execute_email_job(db=db, job_id=jobs[1].id, rate_limiter=limiter, provider_factory=timeout_factory) == "ambiguous"

    # Retry failed should re-queue Job 0 only (not Job 1 ambiguous).
    retry_resp = client.post(f"/api/v1/campaigns/{campaign_id}/retry-failed", headers=headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["affected_jobs"] == 1

    ok_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"id": "msg-recovered", "threadId": "thr-r"})
            )
        ),
    )
    assert execute_email_job(db=db, job_id=jobs[0].id, rate_limiter=limiter, provider_factory=ok_factory) == "sent"

    # Now daily_limit=1 is reached! Retrying ambiguous job explicitly should hit rate_limited.
    client.post(
        f"/api/v1/campaigns/{campaign_id}/retry-failed",
        headers=headers,
        json={"include_ambiguous": True},
    )
    assert execute_email_job(db=db, job_id=jobs[1].id, rate_limiter=limiter, provider_factory=ok_factory) == "rate_limited"


def test_scheduled_campaign_activation_and_cancel(setup_data) -> None:
    """Due scheduled campaigns activate cleanly; cancel stops remaining jobs."""
    client, headers, db, _, contact_list = setup_data
    past_time = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()

    resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Scheduled Drop",
            "contact_list_id": contact_list.id,
            "subject_template": "Hi {{ first_name }}",
            "html_body_template": "<p>Scheduled</p>",
            "scheduled_at": past_time,
            "start_now": False,
        },
    )
    assert resp.status_code == 201
    campaign_id = resp.json()["id"]
    assert resp.json()["status"] == "scheduled"

    activated_jobs = activate_due_scheduled_campaigns(db)
    assert len(activated_jobs) == 2
    camp = db.get(Campaign, campaign_id)
    assert camp is not None and camp.status == "running"

    cancel_resp = client.post(f"/api/v1/campaigns/{campaign_id}/cancel", headers=headers)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["campaign"]["status"] == "cancelled"
    assert cancel_resp.json()["affected_jobs"] == 2
