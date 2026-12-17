"""Optional Sentry / OpenTelemetry hooks and HTTP request tracing middleware."""

import logging
import time
import uuid

from fastapi import FastAPI, Request

from app.core.config import Settings

logger = logging.getLogger(__name__)


def init_observability(app: FastAPI, settings: Settings) -> None:
    """Initialize Sentry, OpenTelemetry (when installed & configured), and request tracing."""
    if settings.sentry_dsn:
        try:
            import sentry_sdk  # type: ignore[import-not-found]

            sentry_sdk.init(
                dsn=settings.sentry_dsn,
                environment=settings.app_env,
                traces_sample_rate=0.2 if settings.app_env == "production" else 1.0,
            )
            logger.info("Sentry SDK initialized.")
        except ImportError:
            logger.warning("SENTRY_DSN is set but sentry-sdk is not installed.")

    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor  # type: ignore[import-not-found]

        FastAPIInstrumentor.instrument_app(app)
        logger.info("OpenTelemetry FastAPI instrumentation enabled.")
    except ImportError:
        pass

    @app.middleware("http")
    async def request_tracing_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        logger.debug(
            "%s %s -> %s (%.2fms) req_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request_id,
        )
        return response
