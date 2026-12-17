"""SQLAlchemy model for reusable email templates."""

import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class EmailTemplate(Base, TimestampMixin):
    """Saved Jinja2 subject and body template owned by a user."""

    __tablename__ = "email_templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    subject_template: Mapped[str] = mapped_column(Text, nullable=False)
    html_body_template: Mapped[str] = mapped_column(Text, nullable=False)
    text_body_template: Mapped[str | None] = mapped_column(Text, nullable=True)
