"""Phase 4 tests for tracking, unsubscribe, suppression, Pub/Sub reply/bounce sync, follow-ups, and analytics."""

import base64
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.analytics.models import EmailEvent, SuppressionEntry
from app.auth.models import GoogleAccount, OAuthToken, User
from app.auth.service import GMAIL_READONLY_SCOPE
from app.campaigns.models import CampaignRecipient, EmailJob
from app.campaigns.service import execute_email_job
from app.contacts.models import Contact, ContactList
from app.core.security import TokenCipher, create_signed_token
from app.database.base import Base
from app.database.session import get_db
from app.email_engine.providers.gmail import GmailProviderAdapter
from app.email_engine.queue.rate_limiter import AccountRateLimiter
from app.email_engine.tracking.service import apply_tracking_and_unsubscribe
from app.main import app


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test_phase4.db"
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
def setup_phase4(db_session: Session):
    """Seed user, GoogleAccount with gmail.send + gmail.readonly, and 3 contacts."""
    user = User(email="owner@example.com", full_name="Owner")
    db_session.add(user)
    db_session.flush()

    account = GoogleAccount(
        user_id=user.id,
        google_subject="sub-phase4",
        email="owner@example.com",
        is_connected=True,
        last_history_id="1000",
    )
    db_session.add(account)
    db_session.flush()

    cipher = TokenCipher()
    db_session.add(
        OAuthToken(
            google_account_id=account.id,
            encrypted_access_token=cipher.encrypt("ya29.phase4-token"),
            encrypted_refresh_token=cipher.encrypt("1//phase4-refresh"),
            scopes=f"https://www.googleapis.com/auth/gmail.send {GMAIL_READONLY_SCOPE}",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )

    contact_list = ContactList(
        user_id=user.id,
        name="Phase 4 Contacts",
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
                email="replier@example.com",
                first_name="Rep",
            ),
            Contact(
                user_id=user.id,
                contact_list_id=contact_list.id,
                email="bouncer@example.com",
                first_name="Bounce",
            ),
            Contact(
                user_id=user.id,
                contact_list_id=contact_list.id,
                email="followup@example.com",
                first_name="Follow",
            ),
        ]
    )
    db_session.commit()

    token = create_signed_token({"sub": user.id, "email": user.email, "purpose": "app_session"})

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, {"Authorization": f"Bearer {token}"}, db_session, user, account, contact_list
    app.dependency_overrides.clear()


def test_tracking_pixel_click_redirect_and_one_click_unsubscribe(setup_phase4) -> None:
    """Verify open pixel, signed click redirect, and RFC 8058 unsubscribe + suppression."""
    client, headers, db, user, _, contact_list = setup_phase4

    # Create a campaign with 1 follow-up step.
    resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Tracking & Unsub Test",
            "contact_list_id": contact_list.id,
            "subject_template": "Hi {{ first_name }}",
            "html_body_template": '<p>Visit <a href="https://example.org/demo">Demo</a></p>',
            "start_now": True,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "followups": [
                {
                    "step_number": 1,
                    "delay_hours": 0,
                    "html_body_template": "<p>Checking in {{ first_name }}.</p>",
                }
            ],
        },
    )
    assert resp.status_code == 201
    campaign_id = resp.json()["id"]

    rec = (
        db.query(CampaignRecipient)
        .filter_by(campaign_id=campaign_id, email="followup@example.com")
        .first()
    )
    assert rec is not None

    tracked_html, _, unsub_headers = apply_tracking_and_unsubscribe(
        html_body=rec.rendered_html,
        text_body="Visit Demo",
        user_id=user.id,
        campaign_id=campaign_id,
        recipient_id=rec.id,
        recipient_email=rec.email,
    )
    assert "List-Unsubscribe" in unsub_headers
    assert unsub_headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

    # Extract open, click, and unsub tokens from generated HTML/headers.
    open_path = tracked_html.split("/api/v1/t/o/")[1].split(".gif")[0]
    click_path = tracked_html.split("/api/v1/t/c/")[1].split('"')[0]
    unsub_path = unsub_headers["List-Unsubscribe"].strip("<>").split("/api/v1/t/u/")[1]

    open_resp = client.get(f"/api/v1/t/o/{open_path}.gif")
    assert open_resp.status_code == 200
    assert open_resp.headers["content-type"] == "image/gif"

    click_resp = client.get(f"/api/v1/t/c/{click_path}", follow_redirects=False)
    assert click_resp.status_code == 302
    assert click_resp.headers["location"] == "https://example.org/demo"

    # RFC 8058 One-Click POST unsubscribe.
    unsub_resp = client.post(f"/api/v1/t/u/{unsub_path}")
    assert unsub_resp.status_code == 200
    assert unsub_resp.json()["status"] == "unsubscribed"

    db.expire_all()
    assert db.query(SuppressionEntry).filter_by(user_id=user.id, email="followup@example.com").first() is not None
    updated_rec = db.get(CampaignRecipient, rec.id)
    assert updated_rec is not None
    assert updated_rec.open_count == 1
    assert updated_rec.click_count == 1

    # Executing initial job for suppressed email must be skipped/cancelled.
    job = db.query(EmailJob).filter_by(campaign_recipient_id=rec.id, step_number=0).first()
    assert job is not None
    assert execute_email_job(db=db, job_id=job.id) == "skipped_suppressed"


def test_pubsub_reply_bounce_stops_followups_and_analytics_reports(setup_phase4) -> None:
    """Reply and bounce via Gmail Pub/Sub stop follow-ups; remaining contact receives follow-up."""
    client, headers, db, user, _, contact_list = setup_phase4

    create_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Sequence Campaign",
            "contact_list_id": contact_list.id,
            "subject_template": "Intro for {{ first_name }}",
            "html_body_template": "<p>Hello {{ first_name }}</p>",
            "start_now": True,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "followups": [
                {
                    "step_number": 1,
                    "delay_hours": 0,
                    "html_body_template": "<p>Followup 1 for {{ first_name }}</p>",
                }
            ],
        },
    )
    campaign_id = create_resp.json()["id"]
    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:63999/0")

    sent_payloads: list[dict] = []

    def _mock_send(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sent_payloads.append(body)
        idx = len(sent_payloads)
        return httpx.Response(200, json={"id": f"gmail-msg-{idx}", "threadId": f"gmail-thr-{idx}"})

    provider_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(transport=httpx.MockTransport(_mock_send)),
    )

    # Send initial (step 0) emails for all 3 recipients.
    step0_jobs = (
        db.query(EmailJob)
        .filter_by(campaign_id=campaign_id, step_number=0)
        .order_by(EmailJob.created_at.asc())
        .all()
    )
    for job in step0_jobs:
        assert (
            execute_email_job(
                db=db, job_id=job.id, rate_limiter=limiter, provider_factory=provider_factory
            )
            == "sent"
        )

    # Confirm 3 follow-up jobs (step_number=1) were scheduled.
    followup_jobs = db.query(EmailJob).filter_by(campaign_id=campaign_id, step_number=1).all()
    assert len(followup_jobs) == 3

    replier_rec = (
        db.query(CampaignRecipient)
        .filter_by(campaign_id=campaign_id, email="replier@example.com")
        .first()
    )
    assert replier_rec is not None and replier_rec.thread_id is not None

    dsn_body_b64 = base64.urlsafe_b64encode(
        b"550 5.1.1 Address not found\nFinal-Recipient: rfc822; bouncer@example.com\n"
    ).decode("ascii")

    def _mock_gmail_history(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/history" in url:
            return httpx.Response(
                200,
                json={
                    "historyId": "1050",
                    "history": [
                        {
                            "messagesAdded": [
                                {"message": {"id": "in-reply-1"}},
                                {"message": {"id": "in-bounce-1"}},
                            ]
                        }
                    ],
                },
            )
        if "/messages/in-reply-1" in url:
            return httpx.Response(
                200,
                json={
                    "id": "in-reply-1",
                    "threadId": replier_rec.thread_id,
                    "snippet": "Sounds good, let's talk!",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "Rep <replier@example.com>"},
                            {"name": "Subject", "value": "Re: Intro for Rep"},
                        ]
                    },
                },
            )
        if "/messages/in-bounce-1" in url:
            return httpx.Response(
                200,
                json={
                    "id": "in-bounce-1",
                    "threadId": "thr-dsn-99",
                    "snippet": "Address not found",
                    "payload": {
                        "mimeType": "text/plain",
                        "headers": [
                            {"name": "From", "value": "Mail Delivery Subsystem <mailer-daemon@googlemail.com>"},
                            {"name": "Subject", "value": "Delivery Status Notification (Failure)"},
                        ],
                        "body": {"data": dsn_body_b64},
                    },
                },
            )
        return httpx.Response(404)

    real_client = httpx.Client
    pubsub_data = base64.b64encode(
        json.dumps({"emailAddress": "owner@example.com", "historyId": "1050"}).encode("utf-8")
    ).decode("ascii")

    with patch(
        "app.email_engine.mailbox_sync.httpx.Client",
        side_effect=lambda *args, **kwargs: real_client(
            transport=httpx.MockTransport(_mock_gmail_history)
        ),
    ):
        webhook_resp = client.post(
            "/api/v1/webhooks/gmail/pubsub",
            json={"message": {"data": pubsub_data, "messageId": "ps-1"}},
        )

    assert webhook_resp.status_code == 200
    wdata = webhook_resp.json()
    assert wdata["replies_matched"] == 1
    assert wdata["bounces_matched"] == 1
    assert wdata["followups_cancelled"] == 2

    db.expire_all()
    # Replier and bouncer follow-ups are cancelled; followup@example.com follow-up sends in-thread!
    for fjob in db.query(EmailJob).filter_by(campaign_id=campaign_id, step_number=1).all():
        rec_email = fjob.recipient.email
        if rec_email in ("replier@example.com", "bouncer@example.com"):
            assert fjob.status == "cancelled"
        else:
            res = execute_email_job(
                db=db, job_id=fjob.id, rate_limiter=limiter, provider_factory=provider_factory
            )
            assert res == "sent"
            assert sent_payloads[-1].get("threadId") == fjob.recipient.thread_id

    # Verify analytics campaign report & overview.
    report_resp = client.get(f"/api/v1/analytics/campaigns/{campaign_id}", headers=headers)
    assert report_resp.status_code == 200
    report = report_resp.json()
    assert report["replies"] == 1
    assert report["bounces"] == 1
    assert "estimates only" in report["tracking_disclaimer"]
    assert db.query(EmailEvent).filter_by(campaign_id=campaign_id).count() >= 6

    overview_resp = client.get("/api/v1/analytics/overview", headers=headers)
    assert overview_resp.status_code == 200
    assert overview_resp.json()["total_replies"] == 1
    assert overview_resp.json()["total_bounces"] == 1
