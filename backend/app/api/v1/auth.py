"""Google OAuth 2.0 and connected account management endpoints."""

import html

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.auth.schemas import (
    DisconnectRequest,
    DisconnectResponse,
    GoogleAuthInitResponse,
    GoogleAuthPollResponse,
    UserProfileResponse,
    UserSummary,
)
from app.auth.service import (
    GoogleOAuthService,
    OAuthConfigurationError,
    OAuthFlowError,
    serialize_google_account,
)
from app.database.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


def get_oauth_service() -> GoogleOAuthService:
    """Dependency factory for GoogleOAuthService (easy to override in tests)."""
    return GoogleOAuthService()


@router.post("/google/init", response_model=GoogleAuthInitResponse)
def init_google_oauth(
    include_sheets: bool = Query(default=False),
    include_gmail_read: bool = Query(default=False),
    include_gmail_compose: bool = Query(default=False),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> GoogleAuthInitResponse:
    """Start a Google OAuth login session and return the consent URL + poll ID."""
    try:
        login_id, auth_url = oauth_service.init_login_session(
            db,
            include_sheets=include_sheets,
            include_gmail_read=include_gmail_read,
            include_gmail_compose=include_gmail_compose,
        )
    except OAuthConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return GoogleAuthInitResponse(login_id=login_id, auth_url=auth_url)


@router.post("/google/link", response_model=GoogleAuthInitResponse)
def init_google_link(
    include_sheets: bool = Query(default=False),
    include_gmail_read: bool = Query(default=False),
    include_gmail_compose: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> GoogleAuthInitResponse:
    """Start OAuth to link an additional Gmail sender account to the active user."""
    try:
        login_id, auth_url = oauth_service.init_login_session(
            db,
            include_sheets=include_sheets,
            include_gmail_read=include_gmail_read,
            include_gmail_compose=include_gmail_compose,
            link_to_user_id=current_user.id,
        )
    except OAuthConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return GoogleAuthInitResponse(login_id=login_id, auth_url=auth_url)


@router.get("/google/callback", response_class=HTMLResponse)
def google_oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> HTMLResponse:
    """Handle Google OAuth redirect callback, store encrypted tokens, and render status page."""
    if error:
        safe_err = html.escape(error)
        return HTMLResponse(
            content=_render_callback_html(
                title="Google Connection Cancelled",
                heading="Connection Failed",
                body=f"Google returned an error: {safe_err}. You can close this tab and try again.",
                success=False,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if not code or not state:
        return HTMLResponse(
            content=_render_callback_html(
                title="Missing OAuth Parameters",
                heading="Connection Failed",
                body="Missing code or state parameter. Please restart sign-in from the extension.",
                success=False,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    try:
        user, account = oauth_service.handle_callback(db=db, code=code, state=state)
    except (OAuthConfigurationError, OAuthFlowError) as exc:
        safe_msg = html.escape(str(exc))
        return HTMLResponse(
            content=_render_callback_html(
                title="Google Connection Error",
                heading="Connection Failed",
                body=safe_msg,
                success=False,
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    safe_email = html.escape(account.email or user.email)
    return HTMLResponse(
        content=_render_callback_html(
            title="Google Account Connected",
            heading="Google Account Connected",
            body=(
                f"Connected as <strong>{safe_email}</strong>. "
                "You can close this tab and return to the QuillPilot extension."
            ),
            success=True,
        ),
        status_code=status.HTTP_200_OK,
    )


@router.get("/google/poll/{login_id}", response_model=GoogleAuthPollResponse)
def poll_google_oauth(
    login_id: str,
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> GoogleAuthPollResponse:
    """Poll whether a browser-based Google OAuth flow has finished."""
    return oauth_service.poll_login_session(db=db, login_id=login_id)


@router.get("/me", response_model=UserProfileResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    """Return the authenticated user and their connected Google accounts."""
    return UserProfileResponse(
        user=UserSummary(
            id=current_user.id,
            email=current_user.email,
            full_name=current_user.full_name,
        ),
        google_accounts=[serialize_google_account(acc) for acc in current_user.google_accounts],
    )


@router.post("/google/disconnect", response_model=DisconnectResponse)
def disconnect_google_account(
    payload: DisconnectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> DisconnectResponse:
    """Revoke and delete stored OAuth tokens for a connected Google account."""
    try:
        revoked = oauth_service.disconnect_account(
            db=db,
            user=current_user,
            google_account_id=payload.google_account_id,
        )
    except OAuthFlowError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return DisconnectResponse(
        disconnected=True,
        google_account_id=payload.google_account_id,
        revoked_with_google=revoked,
    )


def _render_callback_html(title: str, heading: str, body: str, success: bool) -> str:
    badge_bg = "#e6f4ea" if success else "#fce8e6"
    badge_fg = "#137333" if success else "#c5221f"
    badge_label = "Connected" if success else "Error"
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{html.escape(title)}</title>
  </head>
  <body style="font-family: system-ui, sans-serif; background: #f8f9fa; padding: 48px 16px;">
    <div style="max-width: 480px; margin: 0 auto; background: #fff; border-radius: 12px; padding: 28px; box-shadow: 0 2px 10px rgba(0,0,0,0.08);">
      <span style="display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: {badge_bg}; color: {badge_fg}; margin-bottom: 12px;">
        {badge_label}
      </span>
      <h1 style="margin: 0 0 12px; font-size: 20px; color: #202124;">{html.escape(heading)}</h1>
      <p style="margin: 0; font-size: 14px; line-height: 1.5; color: #3c4043;">{body}</p>
    </div>
  </body>
</html>"""
