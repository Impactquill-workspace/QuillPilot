"""Privacy, GDPR/data-portability export, account deletion, and retention cleanup endpoints."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.analytics.models import EmailEvent, SuppressionEntry
from app.auth.dependencies import get_current_user
from app.auth.models import OAuthLoginSession, User
from app.auth.service import GoogleOAuthService
from app.campaigns.models import AuditLog, Campaign
from app.contacts.models import ContactList
from app.core.config import get_settings
from app.database.session import get_db
from app.email_engine.providers.models import SendingProfile
from app.templates.models import EmailTemplate

router = APIRouter(prefix="/privacy", tags=["privacy"])


class AccountDeleteRequest(BaseModel):
    """Explicit confirmation payload before permanently deleting account data."""

    confirm: str


class AccountDeleteResponse(BaseModel):
    """Confirmation after deleting the user and associated records."""

    deleted: bool
    email: str


class RetentionCleanupResponse(BaseModel):
    """Counts of expired records purged by retention policy."""

    retention_days: int
    deleted_login_sessions: int
    deleted_events: int
    deleted_audit_logs: int


def run_retention_cleanup(db: Session, retention_days: int | None = None) -> dict[str, int]:
    """Purge expired login sessions and events/logs older than retention_days."""
    settings = get_settings()
    days = retention_days if retention_days is not None else settings.data_retention_days
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    deleted_sessions = (
        db.query(OAuthLoginSession)
        .filter(OAuthLoginSession.expires_at < now)
        .delete(synchronize_session=False)
    )
    deleted_events = (
        db.query(EmailEvent)
        .filter(EmailEvent.occurred_at < cutoff)
        .delete(synchronize_session=False)
    )
    deleted_audits = (
        db.query(AuditLog)
        .filter(AuditLog.created_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return {
        "retention_days": days,
        "deleted_login_sessions": int(deleted_sessions or 0),
        "deleted_events": int(deleted_events or 0),
        "deleted_audit_logs": int(deleted_audits or 0),
    }


@router.get("/export")
def export_user_data(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Export all user-owned non-secret records for data portability."""
    lists = db.query(ContactList).filter(ContactList.user_id == current_user.id).all()
    templates = db.query(EmailTemplate).filter(EmailTemplate.user_id == current_user.id).all()
    campaigns = db.query(Campaign).filter(Campaign.user_id == current_user.id).all()
    profiles = db.query(SendingProfile).filter(SendingProfile.user_id == current_user.id).all()
    suppressions = (
        db.query(SuppressionEntry).filter(SuppressionEntry.user_id == current_user.id).all()
    )
    events = (
        db.query(EmailEvent)
        .filter(EmailEvent.user_id == current_user.id)
        .order_by(EmailEvent.occurred_at.desc())
        .limit(1000)
        .all()
    )

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": {
            "id": current_user.id,
            "email": current_user.email,
            "full_name": current_user.full_name,
        },
        "google_accounts": [
            {
                "id": acc.id,
                "email": acc.email,
                "is_connected": acc.is_connected,
            }
            for acc in current_user.google_accounts
        ],
        "sending_profiles": [
            {
                "id": prof.id,
                "name": prof.name,
                "provider_type": prof.provider_type,
                "sender_email": prof.sender_email,
            }
            for prof in profiles
        ],
        "contact_lists": [
            {
                "id": cl.id,
                "name": cl.name,
                "source_type": cl.source_type,
                "contacts": [
                    {
                        "email": c.email,
                        "first_name": c.first_name,
                        "last_name": c.last_name,
                        "company": c.company,
                        "custom_fields": c.custom_fields,
                    }
                    for c in cl.contacts
                ],
            }
            for cl in lists
        ],
        "templates": [
            {
                "id": tpl.id,
                "name": tpl.name,
                "subject_template": tpl.subject_template,
            }
            for tpl in templates
        ],
        "campaigns": [
            {
                "id": camp.id,
                "name": camp.name,
                "status": camp.status,
                "provider_type": camp.provider_type,
                "created_at": camp.created_at.isoformat(),
            }
            for camp in campaigns
        ],
        "suppression_list": [
            {"email": s.email, "reason": s.reason, "source": s.source} for s in suppressions
        ],
        "recent_events": [
            {
                "email": ev.email,
                "event_type": ev.event_type,
                "occurred_at": ev.occurred_at.isoformat(),
            }
            for ev in events
        ],
    }


@router.delete("/account", response_model=AccountDeleteResponse)
def delete_user_account(
    payload: AccountDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AccountDeleteResponse:
    """Revoke Google tokens (best-effort) and permanently delete the user and all data."""
    if payload.confirm != "DELETE_MY_ACCOUNT":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Confirmation string must equal 'DELETE_MY_ACCOUNT'.",
        )

    oauth_service = GoogleOAuthService()
    for account in list(current_user.google_accounts):
        if account.is_connected and account.oauth_token:
            try:
                oauth_service.disconnect_account(
                    db=db, user=current_user, google_account_id=account.id
                )
            except Exception:
                pass

    user_email = current_user.email
    # Clean child records explicitly to satisfy RESTRICT constraints on google_accounts / profiles.
    db.query(Campaign).filter(Campaign.user_id == current_user.id).delete(
        synchronize_session=False
    )
    db.query(SendingProfile).filter(SendingProfile.user_id == current_user.id).delete(
        synchronize_session=False
    )
    db.delete(current_user)
    db.commit()
    return AccountDeleteResponse(deleted=True, email=user_email)


@router.post("/retention/cleanup", response_model=RetentionCleanupResponse)
def trigger_retention_cleanup(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RetentionCleanupResponse:
    """Trigger retention cleanup for expired OAuth sessions and old telemetry."""
    _ = current_user
    metrics = run_retention_cleanup(db)
    return RetentionCleanupResponse(**metrics)
