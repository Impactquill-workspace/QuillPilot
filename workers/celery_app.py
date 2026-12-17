"""Celery application configuration for asynchronous email and follow-up jobs."""

from pathlib import Path
import sys

from celery import Celery

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

settings = get_settings()

celery_app = Celery(
    "quillpilot",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "workers.campaign_worker",
        "workers.followup_worker",
        "workers.event_worker",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_always_eager=settings.celery_task_always_eager,
    beat_schedule={
        "poll-scheduled-campaigns-and-retries": {
            "task": "workers.campaign_worker.poll_due_work",
            "schedule": 15.0,
        },
        "reconcile-gmail-mailboxes": {
            "task": "workers.event_worker.sync_all_connected_mailboxes",
            "schedule": 60.0,
        },
        "renew-gmail-watches-daily": {
            "task": "workers.event_worker.renew_expiring_watches",
            "schedule": 86400.0,
        },
        "cleanup-retention-daily": {
            "task": "workers.event_worker.cleanup_retention_data",
            "schedule": 86400.0,
        },
    },
)
