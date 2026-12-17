"""Automated follow-up scheduling tasks (Phase 4)."""

from workers.celery_app import celery_app


@celery_app.task(name="workers.followup_worker.health")
def health() -> str:
    """Placeholder task for follow-up worker registration."""
    return "ok"
