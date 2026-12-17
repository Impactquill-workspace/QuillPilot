# Privacy Policy — QuillPilot

**Effective Date:** December 2026

## 1. Data We Access
- **Google Account Profile (`openid`, `email`, `profile`):** Used to identify your account and display your connected sender address.
- **Gmail Sending (`gmail.send`):** Used solely to transmit emails you compose, schedule, or send as campaign follow-ups.
- **Gmail Read (`gmail.readonly`, optional):** Used solely to detect campaign replies and delivery bounce notifications so pending follow-ups stop automatically.
- **Google Sheets (`spreadsheets.readonly`, optional):** Used solely to import contact rows from spreadsheets you explicitly select.

## 2. Data Protection & Google API User Data Policy
- OAuth access and refresh tokens are encrypted at rest using symmetric Fernet encryption.
- Google user data is never sold, shared with data brokers, or used for advertising.
- Our use and transfer of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements.

## 3. Tracking & Suppression
- Outgoing campaign emails may include tracking pixels, tracked links, and one-click unsubscribe links (`List-Unsubscribe`).
- Unsubscribed and bounced addresses are stored in your suppression list to prevent future unwanted sends.

## 4. Data Retention, Export & Deletion
- Expired login sessions and historical event logs older than `DATA_RETENTION_DAYS` (default 90 days) are automatically purged.
- You may export your data (`GET /api/v1/privacy/export`), disconnect Google accounts (`POST /api/v1/auth/google/disconnect`), or permanently delete your account (`DELETE /api/v1/privacy/account`) at any time.
