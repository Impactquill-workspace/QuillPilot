"""Pydantic schemas for Google OAuth and user account endpoints."""

from pydantic import BaseModel


class GoogleAccountSummary(BaseModel):
    """Public summary of a connected Google account."""

    id: str
    email: str
    display_name: str | None = None
    picture_url: str | None = None
    is_connected: bool
    scopes: list[str] = []


class UserSummary(BaseModel):
    """Public user profile returned to extension and dashboard."""

    id: str
    email: str
    full_name: str | None = None


class UserProfileResponse(BaseModel):
    """Authenticated user profile with connected Google accounts."""

    user: UserSummary
    google_accounts: list[GoogleAccountSummary]


class GoogleAuthInitResponse(BaseModel):
    """OAuth login URL and polling ID returned when starting Google sign-in."""

    login_id: str
    auth_url: str


class GoogleAuthPollResponse(BaseModel):
    """Polling result for an in-flight Google OAuth login session."""

    status: str  # pending | completed | failed | expired
    access_token: str | None = None
    user: UserSummary | None = None
    google_accounts: list[GoogleAccountSummary] = []
    error_message: str | None = None


class DisconnectRequest(BaseModel):
    """Request to disconnect and revoke a Google account."""

    google_account_id: str


class DisconnectResponse(BaseModel):
    """Confirmation after disconnecting a Google account."""

    disconnected: bool
    google_account_id: str
    revoked_with_google: bool
