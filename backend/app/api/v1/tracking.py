"""Public tracking pixel, signed click redirect, and RFC 8058 unsubscribe endpoints."""

import html

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.email_engine.tracking.service import (
    TRANSPARENT_GIF_1X1,
    process_unsubscribe_token,
    record_open_by_token,
    resolve_click_by_token,
)

router = APIRouter(prefix="/t", tags=["tracking"])


@router.get("/o/{token}.gif")
def track_open(
    token: str,
    user_agent: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Record an estimated open event and return a 1x1 transparent GIF."""
    record_open_by_token(db=db, token=token, user_agent=user_agent)
    return Response(
        content=TRANSPARENT_GIF_1X1,
        media_type="image/gif",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0, private",
            "Pragma": "no-cache",
            "Expires": "0",
            "Content-Length": str(len(TRANSPARENT_GIF_1X1)),
            "X-Content-Type-Options": "nosniff",
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.get("/c/{token}")
def track_click(
    token: str,
    user_agent: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Validate signed click URL, log estimated click, and redirect."""
    destination = resolve_click_by_token(db=db, token=token, user_agent=user_agent)
    if not destination:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid tracking link.")
    return RedirectResponse(url=destination, status_code=status.HTTP_302_FOUND)


@router.get("/u/{token}", response_class=HTMLResponse)
def unsubscribe_get(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """Process link-based unsubscribe and show confirmation page."""
    email = process_unsubscribe_token(db=db, token=token, source="link_get")
    if not email:
        return HTMLResponse(
            content="<html><body><h3>Invalid or expired unsubscribe link.</h3></body></html>",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    safe_email = html.escape(email)
    return HTMLResponse(
        content=f"""<!doctype html>
<html lang="en">
  <head><meta charset="UTF-8" /><title>Unsubscribed</title></head>
  <body style="font-family:system-ui,sans-serif;padding:48px;background:#f8f9fa;">
    <div style="max-width:460px;margin:0 auto;background:#fff;padding:24px;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,0.08);">
      <h2 style="margin-top:0;">You have been unsubscribed</h2>
      <p><strong>{safe_email}</strong> has been added to the suppression list and will not receive further messages or follow-ups from this sender.</p>
    </div>
  </body>
</html>""",
        status_code=status.HTTP_200_OK,
    )


@router.post("/u/{token}")
def unsubscribe_one_click_post(token: str, db: Session = Depends(get_db)) -> dict[str, str]:
    """Handle RFC 8058 One-Click List-Unsubscribe POST requests."""
    email = process_unsubscribe_token(db=db, token=token, source="rfc8058_one_click")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired unsubscribe token.",
        )
    return {"status": "unsubscribed", "email": email}
