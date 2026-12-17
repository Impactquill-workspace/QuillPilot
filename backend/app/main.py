"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
import os
import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.analytics import models as _analytics_models  # noqa: F401
from app.api.v1 import api_router
from app.auth import models as _auth_models  # noqa: F401
from app.campaigns import models as _campaigns_models  # noqa: F401
from app.campaigns.service import activate_due_scheduled_campaigns, find_due_retry_job_ids
from app.contacts import models as _contacts_models  # noqa: F401
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.observability import init_observability
from app.database.base import Base
from app.database.session import SessionLocal, engine
from app.email_engine.mailbox_sync import sync_all_connected_accounts
from app.email_engine.providers import models as _providers_models  # noqa: F401
from app.email_engine.queue.dispatcher import enqueue_campaign_jobs
from app.followups import models as _followups_models  # noqa: F401
from app.templates import models as _templates_models  # noqa: F401

logger = logging.getLogger(__name__)


def _eager_scheduler_loop(stop_event: threading.Event) -> None:
    """Poll due scheduled campaigns, retries, and Gmail mailbox replies/bounces."""
    cycle = 0
    while not stop_event.wait(15.0):
        cycle += 1
        db = SessionLocal()
        try:
            due_jobs = activate_due_scheduled_campaigns(db)
            retry_jobs = find_due_retry_job_ids(db)
            all_due = due_jobs + retry_jobs
            if all_due:
                enqueue_campaign_jobs(all_due, delay_min_seconds=3, delay_max_seconds=8)
            if cycle % 2 == 0:
                sync_all_connected_accounts(db, ensure_watch=(cycle % 20 == 2))
        except Exception as exc:
            logger.warning("Eager scheduler poll failed: %s", exc)
        finally:
            db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Ensure local dev database tables exist and start eager scheduler if configured."""
    settings = get_settings()
    if settings.app_env == "development":
        Base.metadata.create_all(bind=engine)

    stop_event = threading.Event()
    scheduler_thread: threading.Thread | None = None
    if settings.celery_task_always_eager and not os.environ.get("PYTEST_CURRENT_TEST"):
        scheduler_thread = threading.Thread(
            target=_eager_scheduler_loop,
            args=(stop_event,),
            daemon=True,
            name="quillpilot-eager-scheduler",
        )
        scheduler_thread.start()

    try:
        yield
    finally:
        stop_event.set()
        if scheduler_thread is not None:
            scheduler_thread.join(timeout=1.0)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    settings = get_settings()
    configure_logging(debug=settings.debug)

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        debug=settings.debug,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=r"^chrome-extension://[a-z]{32}$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(api_router, prefix=settings.api_v1_prefix)
    init_observability(application, settings)
    return application


app = create_app()
