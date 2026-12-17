"""Job enqueue abstraction supporting Redis/Celery workers and local eager mode."""

import logging
import os
import threading
import time

from app.campaigns.service import compute_staggered_countdowns, execute_email_job
from app.core.config import get_settings
from app.database.session import SessionLocal

logger = logging.getLogger(__name__)


def _run_eager_batch(job_plan: list[tuple[str, int]]) -> None:
    """Execute staggered jobs in a background thread when Redis/Celery is not running."""
    prev_offset = 0
    for job_id, offset in job_plan:
        wait_seconds = max(0, offset - prev_offset)
        prev_offset = offset
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        db = SessionLocal()
        try:
            execute_email_job(db=db, job_id=job_id)
        except Exception as exc:
            logger.exception("Background eager job %s failed: %s", job_id, exc)
        finally:
            db.close()


def enqueue_campaign_jobs(
    job_ids: list[str],
    delay_min_seconds: int,
    delay_max_seconds: int,
) -> int:
    """Enqueue recipient jobs onto Celery/Redis or a local background worker thread."""
    if not job_ids:
        return 0

    job_plan = compute_staggered_countdowns(job_ids, delay_min_seconds, delay_max_seconds)
    settings = get_settings()

    if settings.celery_task_always_eager:
        # During pytest runs, do not spawn detached background threads against closed test DBs.
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return len(job_plan)
        thread = threading.Thread(
            target=_run_eager_batch,
            args=(job_plan,),
            daemon=True,
            name="quillpilot-eager-dispatcher",
        )
        thread.start()
        return len(job_plan)

    from workers.campaign_worker import dispatch_email_job

    for job_id, countdown in job_plan:
        dispatch_email_job.apply_async(args=[job_id], countdown=countdown)
    return len(job_plan)
