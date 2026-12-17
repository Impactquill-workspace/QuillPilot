"""Shared contact validation, column mapping, deduplication, and import pipeline."""

import csv
from dataclasses import dataclass
import io
import re
from typing import Any, Iterable

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.orm import Session

from app.contacts.models import Contact, ContactList
from app.contacts.schemas import ImportRowError

STANDARD_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "email": ("email", "e-mail", "email_address", "email address", "mail", "work email"),
    "first_name": ("first_name", "firstname", "first name", "fname", "given_name", "first"),
    "last_name": ("last_name", "lastname", "last name", "lname", "surname", "family_name"),
    "company": ("company", "company_name", "company name", "organization", "org", "account"),
}

MAX_ERROR_SAMPLES = 25


def normalize_field_key(raw_key: str) -> str:
    """Convert arbitrary column header into a safe Jinja2-friendly identifier."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw_key.strip().lower()).strip("_")
    if not cleaned or cleaned[0].isdigit():
        return f"field_{cleaned}" if cleaned else "field"
    return cleaned


def suggest_column_mapping(headers: Iterable[str]) -> dict[str, str]:
    """Infer mapping from canonical contact fields to source column headers."""
    header_list = [h for h in headers if h and h.strip()]
    normalized_lookup = {h.strip().lower(): h for h in header_list}
    mapping: dict[str, str] = {}

    for canonical_field, aliases in STANDARD_FIELD_ALIASES.items():
        for alias in aliases:
            if alias in normalized_lookup:
                mapping[canonical_field] = normalized_lookup[alias]
                break

    if "email" not in mapping:
        for header in header_list:
            if "email" in header.lower():
                mapping["email"] = header
                break

    return mapping


def parse_csv_bytes(raw_bytes: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """Decode CSV bytes (UTF-8 / BOM / Latin-1 fallback) into headers and row dicts."""
    text: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if text is None:
        raise ValueError("Unable to decode CSV file.")

    stream = io.StringIO(text)
    reader = csv.DictReader(stream)
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    headers = [h.strip() for h in reader.fieldnames if h is not None and h.strip()]
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        cleaned_row = {
            (k.strip() if k else ""): (v.strip() if isinstance(v, str) else "")
            for k, v in raw_row.items()
            if k is not None and k.strip()
        }
        if any(cleaned_row.values()):
            rows.append(cleaned_row)

    return headers, rows


@dataclass
class ImportBatchResult:
    """Result metrics from executing an import batch."""

    contact_list: ContactList
    total_rows: int
    imported_count: int
    duplicate_count: int
    invalid_count: int
    detected_headers: list[str]
    applied_mapping: dict[str, str]
    invalid_rows: list[ImportRowError]


def validate_and_normalize_email(raw_email: str) -> str:
    """Validate email syntax without performing slow DNS checks."""
    info = validate_email(raw_email.strip(), check_deliverability=False)
    return info.normalized.lower()


def import_rows_into_list(
    db: Session,
    user_id: str,
    contact_list: ContactList,
    headers: list[str],
    rows: list[dict[str, Any]],
    column_mapping: dict[str, str] | None = None,
) -> ImportBatchResult:
    """Validate, map, deduplicate, and insert contact rows into a ContactList."""
    suggested = suggest_column_mapping(headers)
    applied_mapping = {**suggested, **(column_mapping or {})}

    email_col = applied_mapping.get("email")
    if not email_col:
        raise ValueError(
            "Could not detect an email column. Provide column_mapping with an 'email' field."
        )

    existing_emails: set[str] = {
        row[0].lower()
        for row in db.query(Contact.email)
        .filter(Contact.contact_list_id == contact_list.id)
        .all()
    }

    mapped_source_cols = {
        col for col in applied_mapping.values() if col
    }

    imported_count = 0
    duplicate_count = 0
    invalid_count = 0
    invalid_rows: list[ImportRowError] = []

    for idx, row in enumerate(rows, start=2):  # Row 1 is headers; data starts at row 2.
        raw_email = str(row.get(email_col) or "").strip()
        if not raw_email:
            invalid_count += 1
            if len(invalid_rows) < MAX_ERROR_SAMPLES:
                invalid_rows.append(
                    ImportRowError(row_number=idx, raw_email="", reason="Missing email address.")
                )
            continue

        try:
            normalized_email = validate_and_normalize_email(raw_email)
        except EmailNotValidError as exc:
            invalid_count += 1
            if len(invalid_rows) < MAX_ERROR_SAMPLES:
                invalid_rows.append(
                    ImportRowError(row_number=idx, raw_email=raw_email, reason=str(exc))
                )
            continue

        if normalized_email in existing_emails:
            duplicate_count += 1
            continue

        existing_emails.add(normalized_email)

        first_name = _pick_mapped_value(row, applied_mapping.get("first_name"))
        last_name = _pick_mapped_value(row, applied_mapping.get("last_name"))
        company = _pick_mapped_value(row, applied_mapping.get("company"))

        custom_fields: dict[str, Any] = {}
        for col_name, cell_val in row.items():
            if col_name in mapped_source_cols:
                continue
            val_str = str(cell_val).strip() if cell_val is not None else ""
            if val_str:
                custom_fields[normalize_field_key(col_name)] = val_str

        contact = Contact(
            user_id=user_id,
            contact_list_id=contact_list.id,
            email=normalized_email,
            first_name=first_name,
            last_name=last_name,
            company=company,
            custom_fields=custom_fields,
            validation_status="valid",
        )
        db.add(contact)
        imported_count += 1

    db.commit()
    db.refresh(contact_list)

    return ImportBatchResult(
        contact_list=contact_list,
        total_rows=len(rows),
        imported_count=imported_count,
        duplicate_count=duplicate_count,
        invalid_count=invalid_count,
        detected_headers=headers,
        applied_mapping=applied_mapping,
        invalid_rows=invalid_rows,
    )


def _pick_mapped_value(row: dict[str, Any], column_name: str | None) -> str | None:
    if not column_name:
        return None
    raw_value = row.get(column_name)
    if raw_value is None:
        return None
    cleaned = str(raw_value).strip()
    return cleaned or None
