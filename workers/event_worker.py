"""Mailbox watch renewal and periodic Gmail history reconciliation tasks."""

from datetime import datetime, timedelta, timezone
import logging

from app.auth.models import GoogleAccount
from app.auth.service import GMAIL_READONLY_SCOPE
from app.core.config import get_settings
from app.database.session import SessionLocal
from app.email_engine.mailbox_sync import (
    MailboxSyncError,
    register_gmail_watch,
    sync_all_connected_accounts,
)
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.event_worker.health")
def health() -> str:
    """Placeholder task for event worker registration."""
    return "ok"


@celery_app.task(name="workers.event_worker.sync_all_connected_mailboxes")
def sync_all_connected_mailboxes() -> dict[str, int]:
    """Reconcile Gmail mailbox history across connected accounts with gmail.readonly."""
    db = SessionLocal()
    try:
        return sync_all_connected_accounts(db)
    finally:
        db.close()


@celery_app.task(name="workers.event_worker.renew_expiring_watches")
def renew_expiring_watches() -> dict[str, int]:
    """Renew Gmail Pub/Sub watches expiring within 24 hours."""
    settings = get_settings()
    if not settings.gmail_pubsub_topic:
        return {"renewed": 0}

    db = SessionLocal()
    renewed = 0
    threshold = datetime.now(timezone.utc) + timedelta(hours=24)
    try:
        accounts = (
            db.query(GoogleAccount)
            .filter(GoogleAccount.is_connected.is_(True))
            .all()
        )
        for account in accounts:
            scopes = account.oauth_token.scopes.split(" ") if account.oauth_token else []
            if GMAIL_READONLY_SCOPE not in scopes:
                continue
            exp = account.watch_expiration
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp is None or exp <= threshold:
                try:
                    register_gmail_watch(db=db, account=account)
                    renewed += 1
                except MailboxSyncError as exc:
                    logger.warning("Watch renewal failed for %s: %s", account.email, exc)
    finally:
        db.close()

    return {"renewed": renewed}


@celery_app.task(name="workers.event_worker.cleanup_retention_data")
def cleanup_retention_data() -> dict[str, int]:
    """Purge expired OAuth login sessions and old telemetry beyond retention window."""
    from app.api.v1.privacy import run_retention_cleanup

    db = SessionLocal()
    try:
        return run_retention_cleanup(db)
    finally:
        db.close()
