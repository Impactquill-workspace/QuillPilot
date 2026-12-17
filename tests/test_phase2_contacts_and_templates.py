"""Phase 2 tests for CSV/Google Sheets import, Jinja2 templates, preview, and attachments."""

import base64
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.policy import default as default_email_policy
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import GoogleAccount, OAuthToken, User
from app.auth.service import SHEETS_READONLY_SCOPE
from app.contacts.sheets import extract_spreadsheet_id
from app.core.security import TokenCipher, create_signed_token
from app.database.base import Base
from app.database.session import get_db
from app.email_engine.providers.base import EmailAttachment, EmailPayload
from app.email_engine.providers.gmail import build_raw_mime_message
from app.main import app


@pytest.fixture()
def db_session(tmp_path):
    """Provide an isolated SQLite database session per test."""
    db_file = tmp_path / "test_phase2.db"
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
def authed_client(db_session: Session):
    """Provide TestClient + authenticated user + connected Google account."""
    user = User(email="owner@example.com", full_name="Owner")
    db_session.add(user)
    db_session.flush()

    account = GoogleAccount(
        user_id=user.id,
        google_subject="sub-phase2",
        email="owner@example.com",
        is_connected=True,
    )
    db_session.add(account)
    db_session.flush()

    cipher = TokenCipher()
    db_session.add(
        OAuthToken(
            google_account_id=account.id,
            encrypted_access_token=cipher.encrypt("ya29.sheets-token"),
            encrypted_refresh_token=cipher.encrypt("1//sheets-refresh"),
            scopes=f"openid email profile https://www.googleapis.com/auth/gmail.send {SHEETS_READONLY_SCOPE}",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        )
    )
    db_session.commit()

    token = create_signed_token({"sub": user.id, "email": user.email, "purpose": "app_session"})

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, {"Authorization": f"Bearer {token}"}, account, db_session
    app.dependency_overrides.clear()


def test_csv_import_validation_dedup_and_preview(authed_client) -> None:
    """Import CSV contacts, deduplicate, save template, and render unique previews."""
    client, headers, _, _ = authed_client

    csv_content = (
        "Email Address,First Name,Company,Plan Tier\n"
        "alice@example.com,Alice,Acme Corp,Pro\n"
        "ALICE@example.com,Alice Dup,Acme Corp,Pro\n"
        "bob@example.com,,Beta LLC,\n"
        "not-an-email,Bad,Broken Inc,Free\n"
    )

    resp = client.post(
        "/api/v1/contacts/import/csv",
        headers=headers,
        files={"file": ("leads.csv", csv_content.encode("utf-8"), "text/csv")},
        data={"list_name": "Q4 Leads"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_rows"] == 4
    assert data["imported_count"] == 2
    assert data["duplicate_count"] == 1
    assert data["invalid_count"] == 1
    assert len(data["invalid_rows"]) == 1
    list_id = data["contact_list"]["id"]

    # Verify template validation rejects broken Jinja2 syntax.
    bad_tpl = client.post(
        "/api/v1/templates",
        headers=headers,
        json={
            "name": "Broken",
            "subject_template": "Hi {{ first_name",
            "html_body_template": "<p>Body</p>",
        },
    )
    assert bad_tpl.status_code == 422

    # Save valid template and preview against imported contacts.
    tpl_resp = client.post(
        "/api/v1/templates",
        headers=headers,
        json={
            "name": "Intro",
            "subject_template": "Hi {{ first_name | default('there', true) }} at {{ company }}",
            "html_body_template": "<p>Plan: {{ plan_tier | default('Starter', true) }}</p>",
        },
    )
    assert tpl_resp.status_code == 201
    template_id = tpl_resp.json()["id"]

    preview_resp = client.post(
        "/api/v1/templates/preview",
        headers=headers,
        json={"contact_list_id": list_id, "template_id": template_id, "limit": 10},
    )
    assert preview_resp.status_code == 200
    preview_data = preview_resp.json()
    assert preview_data["total_previewed"] == 2

    by_email = {item["email"]: item for item in preview_data["previews"]}
    assert by_email["alice@example.com"]["rendered_subject"] == "Hi Alice at Acme Corp"
    assert by_email["alice@example.com"]["rendered_html"] == "<p>Plan: Pro</p>"
    assert by_email["alice@example.com"]["missing_variables"] == []

    assert by_email["bob@example.com"]["rendered_subject"] == "Hi there at Beta LLC"
    assert by_email["bob@example.com"]["rendered_html"] == "<p>Plan: Starter</p>"
    assert "first_name" in by_email["bob@example.com"]["missing_variables"]
    assert "plan_tier" in by_email["bob@example.com"]["missing_variables"]


def test_google_sheets_extract_and_import(authed_client) -> None:
    """Inspect and import contacts from Google Sheets API."""
    client, headers, account, db_session = authed_client
    sheet_url = "https://docs.google.com/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms/edit#gid=0"
    assert (
        extract_spreadsheet_id(sheet_url)
        == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
    )

    def _mock_sheets(request: httpx.Request) -> httpx.Response:
        if "/values/" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "values": [
                        ["Email", "First", "Organization", "Role"],
                        ["sara@acme.io", "Sara", "Acme", "CTO"],
                        ["invalid@", "Bad", "None", ""],
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "properties": {"title": "Outbound Prospect List"},
                "sheets": [{"properties": {"sheetId": 0, "title": "Leads"}}],
            },
        )

    real_httpx_client = httpx.Client
    with patch(
        "app.contacts.sheets.httpx.Client",
        side_effect=lambda *args, **kwargs: real_httpx_client(
            transport=httpx.MockTransport(_mock_sheets)
        ),
    ):
        meta_resp = client.post(
            "/api/v1/contacts/sheets/metadata",
            headers=headers,
            json={"spreadsheet_id_or_url": sheet_url},
        )
        assert meta_resp.status_code == 200
        assert meta_resp.json()["title"] == "Outbound Prospect List"
        assert meta_resp.json()["suggested_mapping"]["email"] == "Email"

        imp_resp = client.post(
            "/api/v1/contacts/import/sheets",
            headers=headers,
            json={"spreadsheet_id_or_url": sheet_url, "sheet_name": "Leads"},
        )
        assert imp_resp.status_code == 200
        imp_data = imp_resp.json()
        assert imp_data["imported_count"] == 1
        assert imp_data["invalid_count"] == 1
        assert imp_data["contact_list"]["source_type"] == "google_sheets"

    # Missing sheets scope returns 403.
    account.oauth_token.scopes = "openid email profile https://www.googleapis.com/auth/gmail.send"
    db_session.commit()
    forbidden = client.post(
        "/api/v1/contacts/sheets/metadata",
        headers=headers,
        json={"spreadsheet_id_or_url": sheet_url},
    )
    assert forbidden.status_code == 403


def test_mime_message_with_attachment() -> None:
    """Ensure MIME builder attaches binary payloads cleanly."""
    encoded = build_raw_mime_message(
        EmailPayload(
            sender_email="sender@example.com",
            recipient_email="recipient@example.com",
            subject="With Attachment",
            html_body="<p>See attached.</p>",
            attachments=(
                EmailAttachment(
                    filename="report.txt",
                    content_type="text/plain",
                    content_bytes=b"Quarterly metrics",
                ),
            ),
        )
    )
    padding = "=" * (-len(encoded) % 4)
    parsed = message_from_bytes(
        base64.urlsafe_b64decode(encoded + padding),
        policy=default_email_policy,
    )
    attachments = list(parsed.iter_attachments())
    assert len(attachments) == 1
    assert attachments[0].get_filename() == "report.txt"
    assert attachments[0].get_payload(decode=True) == b"Quarterly metrics"
