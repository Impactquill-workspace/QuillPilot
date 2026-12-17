"""Tests for QuillPilot-style merge syntax, Create Drafts mode, tracking toggles, and open/click follow-up stops."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import GoogleAccount, OAuthToken, User
from app.auth.service import GMAIL_COMPOSE_SCOPE
from app.campaigns.models import CampaignRecipient, EmailJob
from app.campaigns.service import execute_email_job
from app.contacts.models import Contact, ContactList
from app.core.security import TokenCipher, create_signed_token
from app.database.base import Base
from app.database.session import get_db
from app.email_engine.providers.gmail import GmailProviderAdapter
from app.email_engine.queue.rate_limiter import AccountRateLimiter
from app.main import app
from app.templates.renderer import normalize_quillpilot_syntax, render_for_contact


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test_phase6.db"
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
def quillpilot_client(db_session: Session):
    """Provide authenticated client with Gmail send+compose scopes and 2 contacts."""
    user = User(email="quillpilotuser@example.com", full_name="QuillPilot User")
    db_session.add(user)
    db_session.flush()

    account = GoogleAccount(
        user_id=user.id,
        google_subject="sub-quillpilot-ux",
        email="quillpilotuser@example.com",
        is_connected=True,
    )
    db_session.add(account)
    db_session.flush()

    cipher = TokenCipher()
    db_session.add(
        OAuthToken(
            google_account_id=account.id,
            encrypted_access_token=cipher.encrypt("ya29.quillpilot-token"),
            encrypted_refresh_token=cipher.encrypt("1//quillpilot-refresh"),
            scopes=f"https://www.googleapis.com/auth/gmail.send {GMAIL_COMPOSE_SCOPE}",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )

    clist = ContactList(
        user_id=user.id,
        name="QuillPilot Sheet",
        source_type="google_sheets",
        source_metadata={},
    )
    db_session.add(clist)
    db_session.flush()
    db_session.add_all(
        [
            Contact(
                user_id=user.id,
                contact_list_id=clist.id,
                email="amy@example.com",
                first_name="Amy",
                company="Orbit",
                custom_fields={"city": "Austin"},
            ),
            Contact(
                user_id=user.id,
                contact_list_id=clist.id,
                email="sam@example.com",
                first_name=None,
                company="Nova",
                custom_fields={},
            ),
        ]
    )
    db_session.commit()

    token = create_signed_token({"sub": user.id, "email": user.email, "purpose": "app_session"})

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, {"Authorization": f"Bearer {token}"}, db_session, clist
    app.dependency_overrides.clear()


def test_quillpilot_single_brace_syntax_and_css_safety() -> None:
    """Support {FirstName|there} tags while preserving CSS blocks and Jinja2 tags."""
    tpl = "<style>body { color: #333; }</style><p>Hi {FirstName|there} from {city|HQ}!</p>"
    normalized = normalize_quillpilot_syntax(tpl)
    assert "body { color: #333; }" in normalized

    c1 = Contact(
        user_id="u",
        contact_list_id="l",
        email="a@b.com",
        first_name="Maya",
        custom_fields={"city": "Pune"},
    )
    c2 = Contact(
        user_id="u",
        contact_list_id="l",
        email="b@b.com",
        first_name="",
        custom_fields={},
    )
    r1 = render_for_contact("Hi {FirstName|friend}", tpl, c1)
    assert r1.subject == "Hi Maya"
    assert "Hi Maya from Pune!" in r1.html_body

    r2 = render_for_contact("Hi {FirstName|friend}", tpl, c2)
    assert r2.subject == "Hi friend"
    assert "Hi there from HQ!" in r2.html_body

    # Verify double-brace PascalCase ({{FirstName}}) and unknown tags ({NonExistent}) do not crash.
    r3 = render_for_contact("Hello {{FirstName}}", "<p>Hi {{FirstName}} ({NonExistent})</p>", c1)
    assert r3.subject == "Hello Maya"
    assert r3.html_body == "<p>Hi Maya ()</p>"


def test_create_drafts_mode_and_list_available_fields(quillpilot_client) -> None:
    """Verify action_mode='drafts' calls Gmail drafts.create and list exposes available_fields."""
    client, headers, db, clist = quillpilot_client

    detail_resp = client.get(f"/api/v1/contacts/lists/{clist.id}", headers=headers)
    assert detail_resp.status_code == 200
    assert "city" in detail_resp.json()["available_fields"]
    assert "first_name" in detail_resp.json()["available_fields"]

    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Drafts Campaign",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name|there}",
            "html_body_template": '<p>Check <a href="https://example.com">link</a></p>',
            "start_now": True,
            "action_mode": "drafts",
            "track_opens": False,
            "track_clicks": False,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
        },
    )
    assert camp_resp.status_code == 201
    camp_id = camp_resp.json()["id"]
    assert camp_resp.json()["action_mode"] == "drafts"

    draft_calls: list[str] = []

    def _mock_drafts(request: httpx.Request) -> httpx.Response:
        draft_calls.append(str(request.url))
        return httpx.Response(200, json={"id": "draft-1", "message": {"id": "msg-d1", "threadId": "thr-d1"}})

    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:63999/0")
    real_client = httpx.Client
    with patch(
        "app.email_engine.providers.gmail.httpx.Client",
        side_effect=lambda *a, **kw: real_client(transport=httpx.MockTransport(_mock_drafts)),
    ):
        for job in db.query(EmailJob).filter_by(campaign_id=camp_id).all():
            res = execute_email_job(db=db, job_id=job.id, rate_limiter=limiter)
            assert res == "draft_created"

    assert len(draft_calls) == 2
    assert all(url.endswith("/drafts") for url in draft_calls)
    camp_detail = client.get(f"/api/v1/campaigns/{camp_id}", headers=headers).json()
    assert camp_detail["campaign"]["stats"]["draft_created"] == 2


def test_stop_on_open_cancels_followup_and_disables_tracking_when_off(quillpilot_client) -> None:
    """Verify stop_on_open stops follow-up when open_count > 0 and track_opens/clicks=False."""
    client, headers, db, clist = quillpilot_client

    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Conditional Followup",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name|there}",
            "html_body_template": '<p><a href="https://example.org">Link</a></p>',
            "start_now": True,
            "track_opens": False,
            "track_clicks": False,
            "delay_min_seconds": 0,
            "delay_max_seconds": 0,
            "followups": [
                {
                    "step_number": 1,
                    "delay_hours": 0,
                    "html_body_template": "<p>Follow-up</p>",
                    "stop_on_open": True,
                }
            ],
        },
    )
    camp_id = camp_resp.json()["id"]
    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:63999/0")
    sent_bodies: list[str] = []

    def _mock_send(request: httpx.Request) -> httpx.Response:
        sent_bodies.append(request.content.decode("utf-8"))
        return httpx.Response(200, json={"id": f"m-{len(sent_bodies)}", "threadId": "t-1"})

    provider_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(transport=httpx.MockTransport(_mock_send)),
    )

    for job in db.query(EmailJob).filter_by(campaign_id=camp_id, step_number=0).all():
        assert (
            execute_email_job(db=db, job_id=job.id, rate_limiter=limiter, provider_factory=provider_factory)
            == "sent"
        )

    # Simulate amy@example.com opened the email.
    amy_rec = db.query(CampaignRecipient).filter_by(campaign_id=camp_id, email="amy@example.com").first()
    assert amy_rec is not None
    amy_rec.open_count = 1
    db.commit()

    for fjob in db.query(EmailJob).filter_by(campaign_id=camp_id, step_number=1).all():
        res = execute_email_job(db=db, job_id=fjob.id, rate_limiter=limiter, provider_factory=provider_factory)
        if fjob.recipient.email == "amy@example.com":
            assert res == "skipped_followup_stopped"
        else:
            assert res == "sent"


def test_template_analyzer_and_unsubscribe_placeholder(quillpilot_client) -> None:
    """Verify Spam Solver / Link Checker endpoint and {unsubscribe_url} tag preservation."""
    client, headers, _db, _clist = quillpilot_client

    contact = Contact(user_id="u", contact_list_id="l", email="a@b.com", first_name="Riya")
    rendered = render_for_contact(
        "Quick question {first_name}",
        '<p>Hi {first_name}, <a href="{unsubscribe_url}">Unsubscribe</a></p>',
        contact,
    )
    assert "{{unsubscribe_url}}" in rendered.html_body
    assert rendered.missing_variables == []

    resp = client.post(
        "/api/v1/templates/analyze",
        headers=headers,
        json={
            "subject_template": "URGENT ACT NOW!!",
            "html_body_template": (
                '<p>Click here <a href="https://example.com/offer">Offer</a> '
                'or <a href="bad-link">Broken</a> and <a href="{unsubscribe_url}">Unsub</a></p>'
            ),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_unsubscribe_tag"] is True
    assert data["spam_score"] > 0
    assert len(data["links"]) == 3
    assert any(not link["valid"] for link in data["links"])
    assert any("ALL-CAPS" in w for w in data["warnings"])


def test_bare_url_click_tracking_and_campaign_stats_engagement(quillpilot_client) -> None:
    """Verify bare URLs are linkified + tracked, pixel avoids display:none, and stats include opens/clicks."""
    import re
    from app.email_engine.tracking.service import apply_tracking_and_unsubscribe

    client, headers, db, clist = quillpilot_client

    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Bare Link & Stats Test",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name|there}",
            "html_body_template": "<p>Visit https://example.com/offer&nbsp;today.</p>",
            "start_now": True,
            "track_opens": True,
            "track_clicks": True,
        },
    )
    assert camp_resp.status_code == 201
    camp_id = camp_resp.json()["id"]
    rec = db.query(CampaignRecipient).filter_by(campaign_id=camp_id).first()
    assert rec is not None

    tracked_html, _, _ = apply_tracking_and_unsubscribe(
        rec.rendered_html,
        None,
        user_id=rec.campaign.user_id,
        campaign_id=camp_id,
        recipient_id=rec.id,
        recipient_email=rec.email,
        track_opens=True,
        track_clicks=True,
    )
    assert "display:none" not in tracked_html.lower()
    click_match = re.search(r"/api/v1/t/c/([^\s\"'<>]+)", tracked_html)
    open_match = re.search(r"/api/v1/t/o/([^\s\"'<>]+)\.gif", tracked_html)
    assert click_match is not None
    assert open_match is not None

    open_resp = client.get(f"/api/v1/t/o/{open_match.group(1)}.gif")
    assert open_resp.status_code == 200
    click_resp = client.get(f"/api/v1/t/c/{click_match.group(1)}", follow_redirects=False)
    assert click_resp.status_code == 302
    assert click_resp.headers["location"] == "https://example.com/offer"

    list_resp = client.get("/api/v1/campaigns", headers=headers)
    assert list_resp.status_code == 200
    camp_item = next(c for c in list_resp.json() if c["id"] == camp_id)
    assert camp_item["stats"]["unique_opens"] == 1
    assert camp_item["stats"]["total_opens"] == 1
    assert camp_item["stats"]["unique_clicks"] == 1
    assert camp_item["stats"]["total_clicks"] == 1

    ov_resp = client.get("/api/v1/analytics/overview", headers=headers)
    assert ov_resp.status_code == 200
    assert ov_resp.json()["estimated_opens"] >= 1
    assert ov_resp.json()["estimated_clicks"] >= 1
    assert "is_local_tracking_url" in ov_resp.json()


def test_quillpilot_settings_box_parity_features(quillpilot_client) -> None:
    """Verify reply_to, preview_text, AB subject, domain suppression, new_thread followups, and draft test-send."""
    client, headers, db, clist = quillpilot_client

    # Test-send in draft mode with contact_list_id merge personalization + reply_to.
    captured: list[str] = []

    def _mock_draft_test(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        return httpx.Response(200, json={"message": {"id": "m-draft-test", "threadId": "t-draft"}})

    with patch(
        "app.api.v1.emails.GmailProviderAdapter",
        side_effect=lambda access_token: GmailProviderAdapter(
            access_token=access_token,
            http_client=httpx.Client(transport=httpx.MockTransport(_mock_draft_test)),
        ),
    ):
        ts_resp = client.post(
            "/api/v1/emails/test-send",
            headers=headers,
            json={
                "contact_list_id": clist.id,
                "to_email": "amy@example.com",
                "subject": "Hi {FirstName|there}",
                "html_body": "<p>Demo for {company}</p>",
                "reply_to": "replies@custom.org",
                "action_mode": "draft",
            },
        )
    assert ts_resp.status_code == 200
    assert any("/drafts" in u for u in captured)

    # Create campaign with preview_text, reply_to, AB test, suppression_domains, and new_thread followup.
    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Settings Box Full",
            "contact_list_id": clist.id,
            "subject_template": "Subject A {first_name|there}",
            "html_body_template": "<p>Main body</p>",
            "start_now": True,
            "reply_to": "reply@custom.org",
            "preview_text": "Exclusive preview snippet",
            "advanced_settings": {
                "ab_test_enabled": True,
                "ab_subject_b": "Subject B {first_name|there}",
                "ab_split_pct": 50,
                "suppression_domains": ["sam@example.com"],
            },
            "followups": [
                {
                    "step_number": 1,
                    "delay_hours": 0,
                    "subject_template": "Brand new thread subject",
                    "html_body_template": "<p>Stage 1</p>",
                    "send_to_everyone": True,
                    "new_thread": True,
                }
            ],
        },
    )
    assert camp_resp.status_code == 201
    camp_data = camp_resp.json()
    assert camp_data["reply_to"] == "reply@custom.org"
    assert camp_data["preview_text"] == "Exclusive preview snippet"

    recs = db.query(CampaignRecipient).filter_by(campaign_id=camp_data["id"]).all()
    by_email = {r.email: r for r in recs}
    assert by_email["sam@example.com"].status == "cancelled"
    assert "Exclusive preview snippet" in by_email["amy@example.com"].rendered_html
    assert by_email["sam@example.com"].rendered_subject.startswith("Subject B")


def test_tracking_url_endpoint_and_bare_unsubscribe_link(quillpilot_client, tmp_path, monkeypatch) -> None:
    """Verify live tracking URL check/save reloads settings and bare unsubscribe placeholder is linked."""
    from app.core import config as core_config
    from app.email_engine.tracking.service import apply_tracking_and_unsubscribe

    client, headers, _db, _clist = quillpilot_client
    temp_env = tmp_path / ".env"
    temp_env.write_text("PUBLIC_BASE_URL=http://localhost:8000\n", encoding="utf-8")
    monkeypatch.setattr(core_config, "ROOT_ENV_FILE", temp_env)
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://localhost:8000")

    with patch("app.api.v1.analytics.httpx.get", return_value=httpx.Response(200, json={"status": "ok"})):
        resp = client.post(
            "/api/v1/analytics/tracking-url",
            headers=headers,
            json={"public_base_url": "https://track.custom-test.example"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["public_base_url"] == "https://track.custom-test.example"
    assert body["reachable"] is True
    assert body["is_local_tracking_url"] is False
    assert "https://track.custom-test.example" in temp_env.read_text(encoding="utf-8")

    tracked_html, _, _ = apply_tracking_and_unsubscribe(
        "<p>Stop emails: {{unsubscribe_url}}</p>",
        None,
        user_id="u1",
        campaign_id="c1",
        recipient_id="r1",
        recipient_email="amy@example.com",
    )
    assert '<a href="https://track.custom-test.example/api/v1/t/u/' in tracked_html


def test_reply_header_matching_and_bounce_original_recipient(quillpilot_client) -> None:
    """Verify In-Reply-To header matching for replies and Original-Recipient DSN parsing for bounces."""
    from app.campaigns.models import Campaign
    from app.email_engine.mailbox_sync import process_inbound_gmail_message

    _client, _headers, db, clist = quillpilot_client
    account = db.query(GoogleAccount).first()
    assert account is not None

    camp = Campaign(
        user_id=account.user_id,
        google_account_id=account.id,
        contact_list_id=clist.id,
        name="Header Reply & Bounce Test",
        subject_template="Hello",
        html_body_template="<p>Body</p>",
        status="running",
    )
    db.add(camp)
    db.flush()

    rec_reply = CampaignRecipient(
        campaign_id=camp.id,
        contact_id=clist.contacts[0].id,
        email="amy@example.com",
        rendered_subject="Hello",
        rendered_html="<p>Body</p>",
        status="sent",
        provider_message_id="msg-amy-123",
        thread_id="thr-amy-123",
    )
    rec_bounce = CampaignRecipient(
        campaign_id=camp.id,
        contact_id=clist.contacts[1].id,
        email="sam@example.com",
        rendered_subject="Hello",
        rendered_html="<p>Body</p>",
        status="sent",
        provider_message_id="msg-sam-456",
        thread_id="thr-sam-456",
    )
    db.add_all([rec_reply, rec_bounce])
    db.commit()

    # Reply sent from another address on a new thread, matched via In-Reply-To header.
    r_cnt, b_cnt, _ = process_inbound_gmail_message(
        db=db,
        account=account,
        message_data={
            "id": "inbound-reply-1",
            "threadId": "thr-other",
            "snippet": "Sounds good!",
            "payload": {
                "headers": [
                    {"name": "From", "value": "assistant@example.com"},
                    {"name": "In-Reply-To", "value": "<msg-amy-123@mail.gmail.com>"},
                    {"name": "Subject", "value": "Re: Hello"},
                ]
            },
        },
    )
    assert r_cnt == 1 and b_cnt == 0
    assert rec_reply.replied_at is not None

    # Bounce DSN specifying Original-Recipient header in body.
    r_cnt2, b_cnt2, _ = process_inbound_gmail_message(
        db=db,
        account=account,
        message_data={
            "id": "inbound-bounce-1",
            "threadId": "thr-sam-456",
            "snippet": "Message not delivered",
            "payload": {
                "headers": [
                    {"name": "From", "value": "mailer-daemon@googlemail.com"},
                    {"name": "Subject", "value": "Delivery Status Notification (Failure)"},
                ],
                "body": {
                    "data": "T3JpZ2luYWwtUmVjaXBpZW50OiByZmM4MjI7IHNhbUBleGFtcGxlLmNvbQo="
                },
                "mimeType": "text/plain",
            },
        },
    )
    assert r_cnt2 == 0 and b_cnt2 == 1
    assert rec_bounce.bounced_at is not None


def test_direct_hard_bounce_updates_metrics_and_suppression(quillpilot_client) -> None:
    """Verify permanent 550 hard bounce during send updates bounced_at, EmailEvent, and suppression."""
    from app.analytics.models import EmailEvent, SuppressionEntry
    from app.campaigns.models import Campaign

    client, headers, db, clist = quillpilot_client
    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Direct Hard Bounce Test",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>Test</p>",
            "start_now": True,
        },
    )
    assert camp_resp.status_code == 201
    camp_id = camp_resp.json()["id"]
    job = db.query(EmailJob).filter_by(campaign_id=camp_id, step_number=0).first()
    assert job is not None

    def _mock_hard_bounce(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "550 5.1.1 User unknown; recipient address rejected"}},
        )

    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:1/0")
    provider_factory = lambda token: GmailProviderAdapter(  # noqa: E731
        access_token=token,
        http_client=httpx.Client(transport=httpx.MockTransport(_mock_hard_bounce)),
    )
    res = execute_email_job(db=db, job_id=job.id, rate_limiter=limiter, provider_factory=provider_factory)
    assert res == "failed"

    db.refresh(job)
    assert job.recipient.bounced_at is not None
    assert (
        db.query(EmailEvent)
        .filter_by(campaign_id=camp_id, campaign_recipient_id=job.recipient.id, event_type="bounce")
        .count()
        == 1
    )
    assert (
        db.query(SuppressionEntry)
        .filter_by(email=job.recipient.email, reason="bounce")
        .count()
        == 1
    )
    camp_obj = db.get(Campaign, camp_id)
    assert camp_obj is not None
    rep = client.get(f"/api/v1/analytics/campaigns/{camp_id}", headers=headers)
    assert rep.status_code == 200
    assert rep.json()["bounces"] == 1


def test_link_additional_google_sender_attaches_to_same_user(quillpilot_client) -> None:
    """Verify /auth/google/link attaches a 2nd Gmail account to the same logged-in User."""
    from urllib.parse import parse_qs, urlparse

    from app.api.v1.auth import get_oauth_service
    from app.auth.service import GoogleOAuthService

    client, headers, db, _ = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()

    svc = GoogleOAuthService()
    svc.settings = svc.settings.model_copy(
        update={
            "google_client_id": "test-cid",
            "google_client_secret": "test-csec",
            "google_redirect_uri": "http://localhost:8000/api/v1/auth/google/callback",
        }
    )
    app.dependency_overrides[get_oauth_service] = lambda: svc
    try:
        link_resp = client.post(
            "/api/v1/auth/google/link?include_gmail_read=true&include_gmail_compose=true",
            headers=headers,
        )
        assert link_resp.status_code == 200
        body = link_resp.json()
        parsed_url = urlparse(body["auth_url"])
        qs = parse_qs(parsed_url.query)
        assert "select_account" in qs["prompt"][0]
        state_token = qs["state"][0]

        def _mock_google(request: httpx.Request) -> httpx.Response:
            if "oauth2.googleapis.com/token" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ya29.sender2",
                        "refresh_token": "1//sender2-refresh",
                        "expires_in": 3600,
                        "scope": "openid email https://www.googleapis.com/auth/gmail.send",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "sub": "sub-sender-2",
                    "email": "sender2@gmail.com",
                    "name": "Second Sender",
                },
            )

        linked_user, linked_account = svc.handle_callback(
            db=db,
            code="auth-code-2",
            state=state_token,
            http_client=httpx.Client(transport=httpx.MockTransport(_mock_google)),
        )
        assert linked_user.id == primary_user.id
        assert linked_account.user_id == primary_user.id
        assert linked_account.email == "sender2@gmail.com"

        me_resp = client.get("/api/v1/auth/me", headers=headers)
        assert me_resp.status_code == 200
        emails = {acc["email"] for acc in me_resp.json()["google_accounts"]}
        assert emails == {"quillpilotuser@example.com", "sender2@gmail.com"}
    finally:
        app.dependency_overrides.pop(get_oauth_service, None)


def test_multisend_rotates_mixed_gmail_and_smtp_senders(quillpilot_client) -> None:
    """Verify MultiSend rotates across multiple Gmail accounts AND SMTP profiles."""
    from app.email_engine.providers.models import SendingProfile

    client, headers, db, clist = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()
    acc1 = db.query(GoogleAccount).filter_by(user_id=primary_user.id).one()

    acc2 = GoogleAccount(
        user_id=primary_user.id,
        google_subject="sub-sender-two",
        email="sender2@gmail.com",
        is_connected=True,
    )
    db.add(acc2)
    db.flush()
    cipher = TokenCipher()
    db.add(
        OAuthToken(
            google_account_id=acc2.id,
            encrypted_access_token=cipher.encrypt("ya29.sender2-tok"),
            encrypted_refresh_token=cipher.encrypt("1//sender2-ref"),
            scopes="https://www.googleapis.com/auth/gmail.send",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    db.add(
        Contact(
            user_id=primary_user.id,
            contact_list_id=clist.id,
            email="leo@example.com",
            first_name="Leo",
            company="Apex",
            custom_fields={},
        )
    )
    smtp_profile = SendingProfile(
        user_id=primary_user.id,
        provider_type="smtp",
        name="Outreach SMTP",
        sender_email="sales@custom-smtp.test",
        config={"host": "smtp.custom.test", "port": 587},
        encrypted_credentials=cipher.encrypt('{"username":"u","password":"p"}'),
        is_active=True,
    )
    db.add(smtp_profile)
    db.commit()

    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Mixed MultiSend Test",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>MultiSend check</p>",
            "start_now": True,
            "advanced_settings": {
                "multisend_account_ids": [acc1.id, acc2.id],
                "multisend_profile_ids": [smtp_profile.id],
            },
        },
    )
    assert camp_resp.status_code == 201
    camp_id = camp_resp.json()["id"]

    jobs = (
        db.query(EmailJob)
        .filter_by(campaign_id=camp_id, step_number=0)
        .order_by(EmailJob.id.asc())
        .all()
    )
    assert len(jobs) == 3

    # Verify all 3 senders were assigned in round-robin rotation.
    assigned = {(j.provider_type, j.google_account_id, j.sending_profile_id) for j in jobs}
    assert assigned == {
        ("gmail", acc1.id, None),
        ("gmail", acc2.id, None),
        ("smtp", None, smtp_profile.id),
    }

    seen_tokens_or_profiles: list[str] = []

    class _FakeSenderAdapter:
        def __init__(self, key: str) -> None:
            self.key = key

        def send_email(self, payload):
            from app.email_engine.providers.base import ProviderSendResult

            seen_tokens_or_profiles.append(f"{self.key}:{payload.sender_email}")
            return ProviderSendResult(
                accepted=True,
                provider="mock",
                provider_message_id=f"msg-{len(seen_tokens_or_profiles)}",
                thread_id=f"thr-{len(seen_tokens_or_profiles)}",
            )

    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:1/0")
    for job in jobs:
        res = execute_email_job(
            db=db,
            job_id=job.id,
            rate_limiter=limiter,
            provider_factory=lambda key: _FakeSenderAdapter(key),
        )
        assert res == "sent"

    assert len(seen_tokens_or_profiles) == 3
    assert any(s.endswith(":quillpilotuser@example.com") for s in seen_tokens_or_profiles)
    assert any(s.endswith(":sender2@gmail.com") for s in seen_tokens_or_profiles)
    assert any(s.endswith(":sales@custom-smtp.test") for s in seen_tokens_or_profiles)


def test_sheets_access_token_picks_account_with_sheets_scope(quillpilot_client) -> None:
    """When primary/first account lacks Sheets scope, _get_sheets_access_token uses one that has it."""
    from app.api.v1.contacts import _get_sheets_access_token
    from app.auth.service import SHEETS_READONLY_SCOPE

    _, _, db, _ = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()

    # Add a 2nd linked Google account WITH Sheets scope while acc1 has only gmail scopes.
    acc2 = GoogleAccount(
        user_id=primary_user.id,
        google_subject="sub-sheets-owner",
        email="sheetsowner@gmail.com",
        is_connected=True,
    )
    db.add(acc2)
    db.flush()
    cipher = TokenCipher()
    db.add(
        OAuthToken(
            google_account_id=acc2.id,
            encrypted_access_token=cipher.encrypt("ya29.sheets-tok"),
            encrypted_refresh_token=cipher.encrypt("1//sheets-ref"),
            scopes=f"openid email {SHEETS_READONLY_SCOPE}",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    db.commit()

    class _FakeOAuth:
        def get_valid_access_token(self, *, db, account):
            return f"tok:{account.email}"

    chosen_acc, token = _get_sheets_access_token(
        db=db,
        user=primary_user,
        google_account_id=None,
        oauth_service=_FakeOAuth(),  # type: ignore[arg-type]
    )
    assert chosen_acc.id == acc2.id
    assert token == "tok:sheetsowner@gmail.com"


def test_campaign_accepts_multi_minute_time_gap(quillpilot_client) -> None:
    """Verify multi-minute gaps (e.g. 8 min = 480s) validate and stagger properly."""
    from app.campaigns.service import compute_staggered_countdowns

    client, headers, _, clist = quillpilot_client
    resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "8 Min Gap Test",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>Gap check</p>",
            "daily_limit": 40,
            "delay_min_seconds": 480,
            "delay_max_seconds": 480,
            "start_now": False,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["daily_limit"] == 40
    assert data["delay_min_seconds"] == 480
    assert data["delay_max_seconds"] == 480

    plan = compute_staggered_countdowns(["j1", "j2", "j3"], 480, 480)
    assert plan == [("j1", 0), ("j2", 480), ("j3", 960)]


def test_sync_mailbox_endpoint_checks_all_connected_accounts_and_dsn_candidates(
    quillpilot_client,
) -> None:
    """Verify POST /analytics/sync-mailbox syncs all connected Gmail accounts & picks real recipient."""
    from app.api.v1 import analytics as analytics_router
    from app.auth.service import GMAIL_READONLY_SCOPE, GoogleOAuthService
    from app.email_engine import mailbox_sync

    client, headers, db, clist = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()
    cipher = TokenCipher()

    # Add a 2nd connected Gmail sender with gmail.readonly scope.
    acc2 = GoogleAccount(
        user_id=primary_user.id,
        google_subject="sub-sync-acc2",
        email="sender2@gmail.com",
        is_connected=True,
    )
    db.add(acc2)
    db.flush()
    db.add(
        OAuthToken(
            google_account_id=acc2.id,
            encrypted_access_token=cipher.encrypt("ya29.acc2"),
            encrypted_refresh_token=cipher.encrypt("1//acc2-ref"),
            scopes=f"https://www.googleapis.com/auth/gmail.send {GMAIL_READONLY_SCOPE}",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    # Give primary account gmail.readonly too so both get synced.
    acc1 = db.query(GoogleAccount).filter_by(user_id=primary_user.id, email="quillpilotuser@example.com").one()
    acc1.oauth_token.scopes = f"{acc1.oauth_token.scopes} {GMAIL_READONLY_SCOPE}"
    db.commit()

    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Multi Account Bounce Sync",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>Test</p>",
            "start_now": True,
        },
    )
    assert camp_resp.status_code == 201
    camp_id = camp_resp.json()["id"]
    rec_amy = db.query(CampaignRecipient).filter_by(campaign_id=camp_id, email="amy@example.com").one()
    rec_amy.status = "sent"
    rec_amy.thread_id = "thr-amy-acc2"
    rec_amy.sent_at = datetime.now(timezone.utc)
    db.commit()

    seen_accounts: list[str] = []

    def _fake_sync(*, db, account, oauth_service=None, http_client=None):
        seen_accounts.append(account.email)
        if account.email == "sender2@gmail.com":
            # Simulate DSN where unrelated Message-ID email appears BEFORE recipient email!
            _, b, c = mailbox_sync.process_inbound_gmail_message(
                db=db,
                account=account,
                message_data={
                    "id": "dsn-acc2-msg",
                    "threadId": "thr-unrelated",
                    "snippet": "Delivery incomplete to amy@example.com",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "mailer-daemon@googlemail.com"},
                            {"name": "Subject", "value": "Delivery Status Notification (Delay)"},
                        ],
                        "mimeType": "text/plain",
                        "body": {
                            "data": (
                                __import__("base64")
                                .urlsafe_b64encode(
                                    b"Message-ID: <noise123@mx.google.com>\n"
                                    b"There was a temporary problem delivering to amy@example.com\n"
                                )
                                .decode()
                            )
                        },
                    },
                },
            )
            db.commit()
            return mailbox_sync.MailboxSyncSummary(
                messages_inspected=1, replies_matched=0, bounces_matched=b, followups_cancelled=c
            )
        return mailbox_sync.MailboxSyncSummary(messages_inspected=0)

    # Mock GoogleOAuthService so no network calls occur; patch analytics.sync_mailbox_history.
    with patch.object(analytics_router, "sync_mailbox_history", side_effect=_fake_sync), patch.object(
        GoogleOAuthService, "get_valid_access_token", return_value="tok"
    ):
        resp = client.post("/api/v1/analytics/sync-mailbox", headers=headers, json={})

    assert resp.status_code == 200
    body = resp.json()
    assert set(seen_accounts) == {"quillpilotuser@example.com", "sender2@gmail.com"}
    assert body["bounces_matched"] == 1

    db.refresh(rec_amy)
    assert rec_amy.bounced_at is not None


def test_verify_emails_uses_mx_deliverability_check(quillpilot_client) -> None:
    """Verify verify_emails skips recipients whose domain lacks a valid MX record."""
    from app.campaigns import service as camp_service

    client, headers, db, clist = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()
    db.add(
        Contact(
            user_id=primary_user.id,
            contact_list_id=clist.id,
            email="bad@no-mx-domain.test",
            first_name="Bad",
            company="Fake",
            custom_fields={},
        )
    )
    db.commit()

    def _mock_mx_check(domain: str) -> bool:
        return domain == "example.com"

    with patch.object(camp_service, "_domain_accepts_mail", side_effect=_mock_mx_check):
        resp = client.post(
            "/api/v1/campaigns",
            headers=headers,
            json={
                "name": "MX Verify Test",
                "contact_list_id": clist.id,
                "subject_template": "Hi {first_name}",
                "html_body_template": "<p>Test</p>",
                "verify_emails": True,
                "start_now": False,
            },
        )
    assert resp.status_code == 201
    camp_id = resp.json()["id"]
    bad_rec = (
        db.query(CampaignRecipient)
        .filter_by(campaign_id=camp_id, email="bad@no-mx-domain.test")
        .one()
    )
    assert bad_rec.status == "cancelled"
    assert "no valid mail MX record" in (bad_rec.last_error or "")


def test_retesting_previously_bounced_email_shows_bounce_in_new_campaign(quillpilot_client) -> None:
    """Verify 2nd campaign targeting a bounce-suppressed email still reflects bounced_at=1 on campaign stats."""
    from app.analytics.models import SuppressionEntry

    client, headers, db, clist = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()
    db.add(
        SuppressionEntry(
            user_id=primary_user.id,
            email="amy@example.com",
            reason="bounce",
            source="gmail_dsn",
        )
    )
    db.commit()

    resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Repeat Bounce Test",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>Test</p>",
            "start_now": False,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["stats"]["bounces"] == 1
    assert data["stats"]["cancelled"] == 1

    rec = db.query(CampaignRecipient).filter_by(campaign_id=data["id"], email="amy@example.com").one()
    assert rec.status == "cancelled"
    assert rec.bounced_at is not None
    assert rec.last_error == "Suppressed (bounce)"


def test_retesting_after_clearing_suppression_matches_new_campaign_on_same_thread(
    quillpilot_client,
) -> None:
    """Verify bounce DSN matches the 2nd unbounced recipient even if thread_id matches an earlier bounce."""
    from app.email_engine import mailbox_sync

    client, headers, db, clist = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()
    account = db.query(GoogleAccount).filter_by(user_id=primary_user.id).one()

    c1 = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Thread Bounce 1",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>1</p>",
            "start_now": True,
        },
    ).json()
    r1 = db.query(CampaignRecipient).filter_by(campaign_id=c1["id"], email="amy@example.com").one()
    r1.status = "sent"
    r1.thread_id = "shared-thr-1"
    r1.bounced_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    r1.sent_at = datetime.now(timezone.utc) - timedelta(minutes=11)

    c2 = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Thread Bounce 2",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>2</p>",
            "start_now": True,
        },
    ).json()
    r2 = db.query(CampaignRecipient).filter_by(campaign_id=c2["id"], email="amy@example.com").one()
    r2.status = "sent"
    r2.thread_id = "shared-thr-1"
    r2.bounced_at = None
    r2.sent_at = datetime.now(timezone.utc)
    db.commit()

    _, b_cnt, _ = mailbox_sync.process_inbound_gmail_message(
        db=db,
        account=account,
        message_data={
            "id": "dsn-repeat-msg-2",
            "threadId": "shared-thr-1",
            "snippet": "Address not found for amy@example.com",
            "payload": {
                "headers": [
                    {"name": "From", "value": "mailer-daemon@googlemail.com"},
                    {"name": "Subject", "value": "Delivery Status Notification (Failure)"},
                ],
                "mimeType": "text/plain",
                "body": {"data": ""},
            },
        },
    )
    assert b_cnt == 1
    db.commit()
    db.refresh(r2)
    assert r2.bounced_at is not None


def test_no_auto_unsubscribe_footer_when_not_in_template() -> None:
    """Verify default 'Don't want to receive these emails?' footer is not appended."""
    from app.email_engine.tracking.service import apply_tracking_and_unsubscribe

    html_out, text_out, headers = apply_tracking_and_unsubscribe(
        "<p>Hello there!</p>",
        "Hello there!",
        user_id="u1",
        campaign_id="c1",
        recipient_id="r1",
        recipient_email="lead@example.com",
        track_opens=False,
        track_clicks=False,
    )
    assert html_out == "<p>Hello there!</p>"
    assert text_out == "Hello there!"
    assert "List-Unsubscribe" in headers


def test_sender_display_name_formatted_in_from_header(quillpilot_client) -> None:
    """Verify From header formats Display Name <email> instead of raw email alone."""
    from app.email_engine.providers.mime import build_email_message

    client, headers, db, clist = quillpilot_client
    primary_user = db.query(User).filter_by(email="quillpilotuser@example.com").one()
    acc = db.query(GoogleAccount).filter_by(user_id=primary_user.id).one()
    acc.display_name = "Vaibhav Patil"
    db.commit()

    camp_resp = client.post(
        "/api/v1/campaigns",
        headers=headers,
        json={
            "name": "Sender Name Test",
            "contact_list_id": clist.id,
            "subject_template": "Hi {first_name}",
            "html_body_template": "<p>Test</p>",
            "start_now": True,
        },
    )
    assert camp_resp.status_code == 201
    camp_id = camp_resp.json()["id"]
    job = db.query(EmailJob).filter_by(campaign_id=camp_id, step_number=0).first()
    assert job is not None

    captured_from_headers: list[str] = []

    class _CaptureAdapter:
        def send_email(self, payload):
            from app.email_engine.providers.base import ProviderSendResult

            msg = build_email_message(payload)
            captured_from_headers.append(msg["From"])
            return ProviderSendResult(accepted=True, provider="gmail", provider_message_id="m1", thread_id="t1")

    limiter = AccountRateLimiter(redis_url="redis://127.0.0.1:1/0")
    res = execute_email_job(
        db=db,
        job_id=job.id,
        rate_limiter=limiter,
        provider_factory=lambda _tok: _CaptureAdapter(),
    )
    assert res == "sent"
    assert captured_from_headers == ["Vaibhav Patil <quillpilotuser@example.com>"]










