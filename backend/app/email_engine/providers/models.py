"""SQLAlchemy model for optional SMTP and ESP (e.g. Amazon SES) sending profiles."""

import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class SendingProfile(Base, TimestampMixin):
    """User-owned SMTP or Amazon SES sending configuration with encrypted credentials."""

    __tablename__ = "sending_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # smtp | ses
    provider_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    sender_email: Mapped[str] = mapped_column(String(320), nullable=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False)
    daily_limit: Mapped[int] = mapped_column(Integer, default=1000, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
