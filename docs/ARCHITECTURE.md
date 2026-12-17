# Architecture & Implementation Phases

## Core Boundary
- **Extension (`extension/`)**: Gmail DOM integration, popup/options UI, message-passing to background service worker. Does **not** own durable schedules or send queues.
- **Backend (`backend/`)**: Source of truth for OAuth tokens (encrypted), contacts, templates, campaigns, suppression rules, tracking, and provider dispatch.
- **Workers (`workers/`)**: Durable Celery tasks backed by Redis and PostgreSQL.

## Roadmap
- **Phase 0**: Monorepo scaffolding, direct root backend runner, SQLite/PostgreSQL + Alembic setup, Celery app, MV3 Extension & Dashboard skeletons.
- **Phase 1**: Google OAuth 2.0 flow, encrypted token storage, Gmail compose campaign panel, test send via Gmail API (`users.messages.send`).
- **Phase 2**: CSV & Google Sheets import, Jinja2 personalization, recipient preview, attachments.
- **Phase 3**: Per-recipient durable jobs, idempotency, rate limiting, pause/resume/cancel, bounded retries.
- **Phase 4**: Unsubscribe + `List-Unsubscribe` headers, suppression list, Gmail Pub/Sub watch + history sync, bounce/reply detection, follow-up sequences, analytics dashboard.
- **Phase 5**: SMTP & Amazon SES provider adapters, observability (Sentry/OpenTelemetry), OAuth verification & store readiness.
