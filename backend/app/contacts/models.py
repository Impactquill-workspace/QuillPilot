"""SQLAlchemy models for contact lists and imported contacts."""

import uuid

from sqlalchemy import ForeignKey, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin


def _uuid_str() -> str:
    return str(uuid.uuid4())


class ContactList(Base, TimestampMixin):
    """Named collection of contacts owned by a user."""

    __tablename__ = "contact_lists"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    source_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    contacts: Mapped[list["Contact"]] = relationship(
        back_populates="contact_list",
        cascade="all, delete-orphan",
    )


class Contact(Base, TimestampMixin):
    """Individual recipient contact record with merge fields."""

    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint("contact_list_id", "email", name="uq_contacts_list_email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    contact_list_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("contact_lists.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    first_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    custom_fields: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), default="valid", nullable=False)

    contact_list: Mapped["ContactList"] = relationship(back_populates="contacts")
