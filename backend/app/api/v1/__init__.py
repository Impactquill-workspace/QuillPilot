"""API v1 router registration."""

from fastapi import APIRouter

from app.api.v1.analytics import router as analytics_router
from app.api.v1.auth import router as auth_router
from app.api.v1.campaigns import router as campaigns_router
from app.api.v1.contacts import router as contacts_router
from app.api.v1.emails import router as emails_router
from app.api.v1.health import router as health_router
from app.api.v1.privacy import router as privacy_router
from app.api.v1.providers import router as providers_router
from app.api.v1.templates import router as templates_router
from app.api.v1.tracking import router as tracking_router
from app.api.v1.webhooks import router as webhooks_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["health"])
api_router.include_router(auth_router)
api_router.include_router(providers_router)
api_router.include_router(contacts_router)
api_router.include_router(templates_router)
api_router.include_router(campaigns_router)
api_router.include_router(analytics_router)
api_router.include_router(privacy_router)
api_router.include_router(tracking_router)
api_router.include_router(webhooks_router)
api_router.include_router(emails_router)
