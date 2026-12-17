# Production Readiness & Verification Checklist

## 1. Sending Providers: Limits & Failure States

| Provider | Typical Limits | Auth / Setup | Failure & Retry Mapping |
|---|---|---|---|
| **Gmail API** (`gmail`) | Personal `@gmail.com`: ~500/day; Google Workspace: up to 2,000/day (varies by account age/reputation). API quota: per-project & per-user per-minute units. | OAuth 2.0 (`gmail.send` baseline; `gmail.readonly` for reply/bounce sync; `spreadsheets.readonly` for Sheets). | `401` -> auto token refresh once; `403` -> terminal `failed`; `429` / `5xx` -> bounded exponential backoff; `timeout` -> `ambiguous` (no blind resend). |
| **SMTP** (`smtp`) | Depends on relay host (e.g., Postmark, Mailgun, corporate relay). | Host, port, STARTTLS/SSL, encrypted username/password (`SendingProfile`). | `SMTPAuthenticationError` -> `401` terminal; `4xx` SMTP codes -> retryable backoff; `5xx` -> terminal `failed`; `TimeoutError` -> `ambiguous`. |
| **Amazon SES** (`ses`) | Sandbox: 200/day to verified addresses only. Production: dynamic quota per region/account. | IAM access key/secret encrypted at rest + verified sender domain + SNS topic pointing to `POST /api/v1/webhooks/ses/sns`. | `429` / `5xx` -> retryable backoff; `400`/`403` -> terminal `failed`; `timeout` -> `ambiguous`. SES Bounce/Complaint SNS notifications auto-suppress & stop follow-ups. |

## 2. Google OAuth Verification & Security Review
- Configure OAuth Consent Screen with verified app name, logo, support email, and hosted `PRIVACY_POLICY.md`.
- Keep requested scopes least-privilege (`gmail.send` initially; `spreadsheets.readonly` and `gmail.readonly` only when user enables Sheets or reply/bounce sync).
- Because `gmail.send` and `gmail.readonly` are **Restricted Scopes**, production public launch (>100 users) requires Google OAuth App Verification and potentially a **CASA Tier 2/3** independent security assessment.
- Set `APP_ENV=production`, a 32+ char `SECRET_KEY`, and a dedicated Fernet `TOKEN_ENCRYPTION_KEY` before deploying.

## 3. Monitoring, Retention & Data Deletion
- **Readiness probe:** `GET /api/v1/ready` verifies database connectivity (`SELECT 1`).
- **Observability:** Configure `SENTRY_DSN` (and install `sentry-sdk` / `opentelemetry-instrumentation-fastapi` in production) + trace `X-Request-ID` headers.
- **Retention & Privacy:** `DATA_RETENTION_DAYS` (default `90`) purges expired login sessions and aged telemetry daily via Celery Beat (`workers.event_worker.cleanup_retention_data`) or `POST /api/v1/privacy/retention/cleanup`.
- **User Rights:** Users can export all personal records (`GET /api/v1/privacy/export`) or revoke tokens and delete their entire account (`DELETE /api/v1/privacy/account`).

## 4. Chrome Web Store Listing & Support Process
- Package `extension/dist` as a `.zip` after `npm run build` inside `extension/`.
- Justify `storage` permission and `https://mail.google.com/*` + backend API host permissions in the Chrome Web Store privacy tab.
- Clearly disclose open/click tracking as estimates and never claim guaranteed inbox placement.
- Publish support contact email and issue triage process alongside the store listing.
