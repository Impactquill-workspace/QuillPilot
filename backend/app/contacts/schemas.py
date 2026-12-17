"""Pydantic schemas for contact lists, contacts, CSV upload, and Google Sheets import."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ContactSummary(BaseModel):
    """Serialized contact record."""

    id: str
    email: str
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    validation_status: str


class ContactListSummary(BaseModel):
    """Contact list metadata with total contact count."""

    id: str
    name: str
    source_type: str
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    contact_count: int
    created_at: datetime


class ContactListDetailResponse(BaseModel):
    """Detailed contact list with paginated contacts and available merge fields."""

    contact_list: ContactListSummary
    contacts: list[ContactSummary]
    total_contacts: int
    available_fields: list[str] = Field(default_factory=list)


class CreateContactListRequest(BaseModel):
    """Request to create an empty contact list."""

    name: str = Field(min_length=1, max_length=255)


class ImportRowError(BaseModel):
    """Single row-level validation failure during import."""

    row_number: int
    raw_email: str
    reason: str


class ImportContactsResponse(BaseModel):
    """Summary returned after importing contacts from CSV or Google Sheets."""

    contact_list: ContactListSummary
    total_rows: int
    imported_count: int
    duplicate_count: int
    invalid_count: int
    detected_headers: list[str]
    applied_mapping: dict[str, str]
    invalid_rows: list[ImportRowError] = Field(default_factory=list)


class SheetMetadataRequest(BaseModel):
    """Request to inspect tabs and headers of a Google Spreadsheet."""

    google_account_id: str | None = None
    spreadsheet_id_or_url: str = Field(min_length=5)
    sheet_name: str | None = None


class SheetTabInfo(BaseModel):
    """Single worksheet tab metadata."""

    sheet_id: int
    title: str


class SheetMetadataResponse(BaseModel):
    """Spreadsheet title, worksheet tabs, and preview headers/mapping."""

    spreadsheet_id: str
    title: str
    sheets: list[SheetTabInfo]
    selected_sheet: str
    headers: list[str]
    suggested_mapping: dict[str, str]
    sample_rows: list[dict[str, str]] = Field(default_factory=list)


class GoogleSheetsImportRequest(BaseModel):
    """Request to import contacts from a Google Spreadsheet worksheet."""

    google_account_id: str | None = None
    spreadsheet_id_or_url: str = Field(min_length=5)
    sheet_name: str | None = None
    list_name: str | None = Field(default=None, max_length=255)
    contact_list_id: str | None = None
    column_mapping: dict[str, str] | None = None
