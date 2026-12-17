"""SMTP and Amazon SES sending profile management endpoints."""

from datetime import datetime
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.core.security import TokenCipher
from app.database.session import get_db
from app.email_engine.providers.models import SendingProfile

router = APIRouter(prefix="/providers", tags=["providers"])


class SendingProfileSummary(BaseModel):
    """Public metadata for an SMTP or Amazon SES sending profile (no secrets)."""

    id: str
    name: str
    provider_type: str
    sender_email: str
    config: dict[str, Any]
    daily_limit: int
    is_active: bool
    created_at: datetime


class CreateSMTPProfileRequest(BaseModel):
    """Create an encrypted SMTP sending profile."""

    name: str = Field(min_length=1, max_length=255)
    sender_email: EmailStr
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str = Field(default="", max_length=255)
    password: str = Field(default="", max_length=512)
    use_tls: bool = True
    use_ssl: bool = False
    daily_limit: int = Field(default=500, ge=1, le=10000)


class CreateSESProfileRequest(BaseModel):
    """Create an encrypted Amazon SES sending profile."""

    name: str = Field(min_length=1, max_length=255)
    sender_email: EmailStr
    region: str = Field(default="us-east-1", min_length=3, max_length=32)
    access_key_id: str = Field(min_length=10, max_length=128)
    secret_access_key: str = Field(min_length=10, max_length=256)
    configuration_set: str | None = Field(default=None, max_length=255)
    daily_limit: int = Field(default=5000, ge=1, le=100000)


def _serialize_profile(profile: SendingProfile) -> SendingProfileSummary:
    return SendingProfileSummary(
        id=profile.id,
        name=profile.name,
        provider_type=profile.provider_type,
        sender_email=profile.sender_email,
        config=profile.config or {},
        daily_limit=profile.daily_limit,
        is_active=profile.is_active,
        created_at=profile.created_at,
    )


@router.get("", response_model=list[SendingProfileSummary])
def list_sending_profiles(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SendingProfileSummary]:
    """List SMTP and SES sending profiles owned by the user."""
    profiles = (
        db.query(SendingProfile)
        .filter(SendingProfile.user_id == current_user.id)
        .order_by(SendingProfile.created_at.desc())
        .all()
    )
    return [_serialize_profile(p) for p in profiles]


@router.post("/smtp", response_model=SendingProfileSummary, status_code=status.HTTP_201_CREATED)
def create_smtp_profile(
    payload: CreateSMTPProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SendingProfileSummary:
    """Create a new SMTP sending profile with encrypted credentials."""
    cipher = TokenCipher()
    encrypted = cipher.encrypt(
        json.dumps({"username": payload.username, "password": payload.password})
    )
    profile = SendingProfile(
        user_id=current_user.id,
        name=payload.name.strip(),
        provider_type="smtp",
        sender_email=str(payload.sender_email).lower(),
        config={
            "host": payload.host.strip(),
            "port": payload.port,
            "use_tls": payload.use_tls,
            "use_ssl": payload.use_ssl,
        },
        encrypted_credentials=encrypted,
        daily_limit=payload.daily_limit,
        is_active=True,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return _serialize_profile(profile)


@router.post("/ses", response_model=SendingProfileSummary, status_code=status.HTTP_201_CREATED)
def create_ses_profile(
    payload: CreateSESProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SendingProfileSummary:
    """Create a new Amazon SES sending profile with encrypted IAM credentials."""
    cipher = TokenCipher()
    encrypted = cipher.encrypt(
        json.dumps(
            {
                "access_key_id": payload.access_key_id.strip(),
                "secret_access_key": payload.secret_access_key.strip(),
            }
        )
    )
    profile = SendingProfile(
        user_id=current_user.id,
        name=payload.name.strip(),
        provider_type="ses",
        sender_email=str(payload.sender_email).lower(),
        config={
            "region": payload.region.strip(),
            "configuration_set": payload.configuration_set,
        },
        encrypted_credentials=encrypted,
        daily_limit=payload.daily_limit,
        is_active=True,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return _serialize_profile(profile)


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sending_profile(
    profile_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete an SMTP or SES sending profile."""
    profile = (
        db.query(SendingProfile)
        .filter(SendingProfile.id == profile_id, SendingProfile.user_id == current_user.id)
        .first()
    )
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sending profile not found.",
        )
    db.delete(profile)
    db.commit()
