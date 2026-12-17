"""Google OAuth 2.0 authorization, token encryption, refresh, and revocation service."""

from datetime import datetime, timedelta, timezone
import logging
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.auth.models import GoogleAccount, OAuthLoginSession, OAuthToken, User
from app.auth.schemas import GoogleAccountSummary, GoogleAuthPollResponse, UserSummary
from app.core.config import get_settings
from app.core.security import TokenCipher, create_signed_token, verify_signed_token

logger = logging.getLogger(__name__)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"

SHEETS_READONLY_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"

DEFAULT_OAUTH_SCOPES = (
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.send",
)

LOGIN_SESSION_TTL_SECONDS = 600
APP_SESSION_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days


class OAuthConfigurationError(RuntimeError):
    """Raised when Google OAuth client credentials are not configured."""


class OAuthFlowError(RuntimeError):
    """Raised when OAuth code exchange, state verification, or refresh fails."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def serialize_google_account(account: GoogleAccount) -> GoogleAccountSummary:
    """Convert ORM GoogleAccount into a safe API summary without tokens."""
    scopes: list[str] = []
    if account.oauth_token and account.oauth_token.scopes:
        scopes = [s for s in account.oauth_token.scopes.split(" ") if s]
    return GoogleAccountSummary(
        id=account.id,
        email=account.email,
        display_name=account.display_name,
        picture_url=account.picture_url,
        is_connected=account.is_connected,
        scopes=scopes,
    )


class GoogleOAuthService:
    """Coordinates Google OAuth 2.0 flows and encrypted credential lifecycle."""

    def __init__(self, cipher: TokenCipher | None = None) -> None:
        self.settings = get_settings()
        self.cipher = cipher or TokenCipher()

    def _require_oauth_config(self) -> None:
        if not self.settings.google_client_id or not self.settings.google_client_secret:
            raise OAuthConfigurationError(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env."
            )

    def init_login_session(
        self,
        db: Session,
        include_sheets: bool = False,
        include_gmail_read: bool = False,
        include_gmail_compose: bool = False,
        link_to_user_id: str | None = None,
    ) -> tuple[str, str]:
        """Create a pending login session and return (login_id, google_auth_url)."""
        self._require_oauth_config()
        login_session = OAuthLoginSession(
            status="pending",
            expires_at=_utc_now() + timedelta(seconds=LOGIN_SESSION_TTL_SECONDS),
        )
        db.add(login_session)
        db.commit()
        db.refresh(login_session)

        scopes = list(DEFAULT_OAUTH_SCOPES)
        if include_sheets and SHEETS_READONLY_SCOPE not in scopes:
            scopes.append(SHEETS_READONLY_SCOPE)
        if include_gmail_read and GMAIL_READONLY_SCOPE not in scopes:
            scopes.append(GMAIL_READONLY_SCOPE)
        if include_gmail_compose and GMAIL_COMPOSE_SCOPE not in scopes:
            scopes.append(GMAIL_COMPOSE_SCOPE)

        state_claims: dict[str, object] = {
            "purpose": "google_oauth",
            "login_id": login_session.id,
        }
        if link_to_user_id:
            state_claims["link_to_user_id"] = link_to_user_id

        state = create_signed_token(
            state_claims,
            expires_in_seconds=LOGIN_SESSION_TTL_SECONDS,
        )
        params = {
            "client_id": self.settings.google_client_id,
            "redirect_uri": self.settings.google_redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "select_account consent" if link_to_user_id else "consent",
            "state": state,
        }
        return login_session.id, f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    def handle_callback(
        self,
        db: Session,
        code: str,
        state: str,
        http_client: httpx.Client | None = None,
    ) -> tuple[User, GoogleAccount]:
        """Verify state, exchange authorization code, and store encrypted tokens."""
        self._require_oauth_config()

        try:
            claims = verify_signed_token(state)
        except ValueError as exc:
            raise OAuthFlowError(f"Invalid OAuth state: {exc}") from exc

        if claims.get("purpose") != "google_oauth" or not claims.get("login_id"):
            raise OAuthFlowError("OAuth state does not match login flow.")

        login_id = str(claims["login_id"])
        login_session = db.get(OAuthLoginSession, login_id)
        if not login_session:
            raise OAuthFlowError("OAuth login session was not found.")

        close_client = http_client is None
        client = http_client or httpx.Client(timeout=15.0)
        try:
            token_resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": self.settings.google_client_id,
                    "client_secret": self.settings.google_client_secret,
                    "redirect_uri": self.settings.google_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_resp.status_code != 200:
                self._mark_login_failed(db, login_session, "Failed to exchange Google OAuth code.")
                raise OAuthFlowError(
                    f"Google token exchange failed ({token_resp.status_code}): {token_resp.text}"
                )

            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                self._mark_login_failed(db, login_session, "Google response omitted access_token.")
                raise OAuthFlowError("Google token response omitted access_token.")

            userinfo_resp = client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if userinfo_resp.status_code != 200:
                self._mark_login_failed(db, login_session, "Failed to fetch Google user profile.")
                raise OAuthFlowError(
                    f"Google userinfo request failed ({userinfo_resp.status_code})."
                )
            userinfo = userinfo_resp.json()
        finally:
            if close_client:
                client.close()

        google_subject = str(userinfo.get("sub") or "")
        email = str(userinfo.get("email") or "").lower().strip()
        if not google_subject or not email:
            self._mark_login_failed(db, login_session, "Google profile missing sub or email.")
            raise OAuthFlowError("Google profile did not include subject or email.")

        link_to_user_id = claims.get("link_to_user_id")
        if link_to_user_id:
            user = db.get(User, str(link_to_user_id))
            if not user:
                self._mark_login_failed(
                    db,
                    login_session,
                    "Target user for linked Google account was not found.",
                )
                raise OAuthFlowError("Target user for linked Google account was not found.")
        else:
            user = db.query(User).filter(User.email == email).first()
            if not user:
                user = User(email=email, full_name=userinfo.get("name"))
                db.add(user)
                db.flush()
            elif userinfo.get("name") and not user.full_name:
                user.full_name = userinfo.get("name")

        account = (
            db.query(GoogleAccount)
            .filter(GoogleAccount.google_subject == google_subject)
            .first()
        )
        if not account:
            account = GoogleAccount(
                user_id=user.id,
                google_subject=google_subject,
                email=email,
                display_name=userinfo.get("name"),
                picture_url=userinfo.get("picture"),
                is_connected=True,
            )
            db.add(account)
            db.flush()
        else:
            account.user_id = user.id
            account.email = email
            account.display_name = userinfo.get("name") or account.display_name
            account.picture_url = userinfo.get("picture") or account.picture_url
            account.is_connected = True

        expires_in = int(token_data.get("expires_in", 3600))
        expires_at = _utc_now() + timedelta(seconds=expires_in)
        scopes = str(token_data.get("scope") or " ".join(DEFAULT_OAUTH_SCOPES))
        encrypted_access = self.cipher.encrypt(access_token)
        raw_refresh = token_data.get("refresh_token")

        oauth_token = (
            db.query(OAuthToken)
            .filter(OAuthToken.google_account_id == account.id)
            .first()
        )
        if not oauth_token:
            oauth_token = OAuthToken(
                google_account_id=account.id,
                encrypted_access_token=encrypted_access,
                encrypted_refresh_token=self.cipher.encrypt(raw_refresh) if raw_refresh else None,
                scopes=scopes,
                expires_at=expires_at,
            )
            db.add(oauth_token)
        else:
            oauth_token.encrypted_access_token = encrypted_access
            if raw_refresh:
                oauth_token.encrypted_refresh_token = self.cipher.encrypt(raw_refresh)
            oauth_token.scopes = scopes
            oauth_token.expires_at = expires_at

        app_token = create_signed_token(
            {"sub": user.id, "email": user.email, "purpose": "app_session"},
            expires_in_seconds=APP_SESSION_TTL_SECONDS,
        )
        login_session.status = "completed"
        login_session.user_id = user.id
        login_session.session_token = app_token
        login_session.error_message = None

        db.commit()
        db.refresh(user)
        db.refresh(account)
        return user, account

    def _mark_login_failed(
        self, db: Session, login_session: OAuthLoginSession, message: str
    ) -> None:
        login_session.status = "failed"
        login_session.error_message = message
        db.commit()

    def poll_login_session(self, db: Session, login_id: str) -> GoogleAuthPollResponse:
        """Check status of an OAuth login session and return one-time session token."""
        login_session = db.get(OAuthLoginSession, login_id)
        if not login_session:
            return GoogleAuthPollResponse(status="expired", error_message="Login session not found.")

        expires_at = _ensure_aware_utc(login_session.expires_at)
        if login_session.status == "pending" and expires_at and _utc_now() > expires_at:
            login_session.status = "expired"
            db.commit()
            return GoogleAuthPollResponse(status="expired", error_message="Login session timed out.")

        if login_session.status == "failed":
            return GoogleAuthPollResponse(
                status="failed",
                error_message=login_session.error_message or "Google sign-in failed.",
            )

        if login_session.status == "completed" and login_session.session_token and login_session.user_id:
            user = db.get(User, login_session.user_id)
            if not user:
                return GoogleAuthPollResponse(status="failed", error_message="User record missing.")
            accounts = [serialize_google_account(acc) for acc in user.google_accounts]
            token = login_session.session_token
            # Clear one-time token after retrieval by the client.
            login_session.session_token = None
            db.commit()
            return GoogleAuthPollResponse(
                status="completed",
                access_token=token,
                user=UserSummary(id=user.id, email=user.email, full_name=user.full_name),
                google_accounts=accounts,
            )

        return GoogleAuthPollResponse(status=login_session.status)

    def get_valid_access_token(
        self,
        db: Session,
        account: GoogleAccount,
        force_refresh: bool = False,
        http_client: httpx.Client | None = None,
    ) -> str:
        """Return a valid Google access token, refreshing it if expired or forced."""
        if not account.is_connected or not account.oauth_token:
            raise OAuthFlowError("Google account is disconnected. Please reconnect.")

        token_row = account.oauth_token
        expires_at = _ensure_aware_utc(token_row.expires_at)
        needs_refresh = force_refresh or (
            expires_at is not None and _utc_now() >= expires_at - timedelta(seconds=60)
        )

        if not needs_refresh:
            return self.cipher.decrypt(token_row.encrypted_access_token)

        if not token_row.encrypted_refresh_token:
            account.is_connected = False
            db.commit()
            raise OAuthFlowError("Access token expired and no refresh token is available.")

        self._require_oauth_config()
        refresh_token = self.cipher.decrypt(token_row.encrypted_refresh_token)

        close_client = http_client is None
        client = http_client or httpx.Client(timeout=15.0)
        try:
            resp = client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": self.settings.google_client_id,
                    "client_secret": self.settings.google_client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        finally:
            if close_client:
                client.close()

        if resp.status_code != 200:
            logger.warning("Google token refresh failed for account %s: %s", account.id, resp.text)
            if resp.status_code in (400, 401):
                account.is_connected = False
                db.commit()
            raise OAuthFlowError("Google authorization expired. Please reconnect your account.")

        refreshed = resp.json()
        new_access_token = refreshed.get("access_token")
        if not new_access_token:
            raise OAuthFlowError("Google refresh response omitted access_token.")

        expires_in = int(refreshed.get("expires_in", 3600))
        token_row.encrypted_access_token = self.cipher.encrypt(new_access_token)
        token_row.expires_at = _utc_now() + timedelta(seconds=expires_in)
        db.commit()
        return new_access_token

    def disconnect_account(
        self,
        db: Session,
        user: User,
        google_account_id: str,
        http_client: httpx.Client | None = None,
    ) -> bool:
        """Revoke token with Google (best-effort) and remove stored credentials."""
        account = (
            db.query(GoogleAccount)
            .filter(
                GoogleAccount.id == google_account_id,
                GoogleAccount.user_id == user.id,
            )
            .first()
        )
        if not account:
            raise OAuthFlowError("Google account not found for this user.")

        revoked_with_google = False
        if account.oauth_token:
            token_to_revoke = None
            if account.oauth_token.encrypted_refresh_token:
                token_to_revoke = self.cipher.decrypt(account.oauth_token.encrypted_refresh_token)
            else:
                token_to_revoke = self.cipher.decrypt(account.oauth_token.encrypted_access_token)

            if token_to_revoke:
                close_client = http_client is None
                client = http_client or httpx.Client(timeout=10.0)
                try:
                    resp = client.post(GOOGLE_REVOKE_URL, params={"token": token_to_revoke})
                    revoked_with_google = resp.status_code == 200
                except httpx.HTTPError as exc:
                    logger.warning("Google token revoke request failed: %s", exc)
                finally:
                    if close_client:
                        client.close()

            db.delete(account.oauth_token)

        account.is_connected = False
        db.commit()
        return revoked_with_google
