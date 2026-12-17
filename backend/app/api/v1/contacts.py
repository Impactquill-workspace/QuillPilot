"""Contact lists, CSV upload, and Google Sheets import endpoints."""

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.models import GoogleAccount, User
from app.auth.service import (
    SHEETS_READONLY_SCOPE,
    GoogleOAuthService,
    OAuthConfigurationError,
    OAuthFlowError,
)
from app.contacts.importer import (
    import_rows_into_list,
    parse_csv_bytes,
    suggest_column_mapping,
)
from app.contacts.models import Contact, ContactList
from app.contacts.schemas import (
    ContactListDetailResponse,
    ContactListSummary,
    ContactSummary,
    CreateContactListRequest,
    GoogleSheetsImportRequest,
    ImportContactsResponse,
    SheetMetadataRequest,
    SheetMetadataResponse,
)
from app.contacts.sheets import (
    GoogleSheetsError,
    extract_spreadsheet_id,
    fetch_sheet_rows,
    fetch_spreadsheet_metadata,
)
from app.database.session import get_db

router = APIRouter(prefix="/contacts", tags=["contacts"])

MAX_CSV_BYTES = 5 * 1024 * 1024  # 5 MB


def get_oauth_service() -> GoogleOAuthService:
    """Dependency factory for GoogleOAuthService."""
    return GoogleOAuthService()


def _serialize_contact_list(db: Session, contact_list: ContactList) -> ContactListSummary:
    count = (
        db.query(func.count(Contact.id))
        .filter(Contact.contact_list_id == contact_list.id)
        .scalar()
        or 0
    )
    return ContactListSummary(
        id=contact_list.id,
        name=contact_list.name,
        source_type=contact_list.source_type,
        source_metadata=contact_list.source_metadata or {},
        contact_count=int(count),
        created_at=contact_list.created_at,
    )


def _get_owned_list(db: Session, user_id: str, list_id: str) -> ContactList:
    contact_list = (
        db.query(ContactList)
        .filter(ContactList.id == list_id, ContactList.user_id == user_id)
        .first()
    )
    if not contact_list:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Contact list not found.",
        )
    return contact_list


def _resolve_target_list(
    db: Session,
    user: User,
    contact_list_id: str | None,
    list_name: str | None,
    source_type: str,
    source_metadata: dict,
) -> ContactList:
    if contact_list_id:
        return _get_owned_list(db, user.id, contact_list_id)

    resolved_name = (list_name or "").strip()
    if not resolved_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either contact_list_id or list_name.",
        )

    contact_list = ContactList(
        user_id=user.id,
        name=resolved_name,
        source_type=source_type,
        source_metadata=source_metadata,
    )
    db.add(contact_list)
    db.flush()
    return contact_list


def _get_sheets_access_token(
    db: Session,
    user: User,
    google_account_id: str | None,
    oauth_service: GoogleOAuthService,
) -> tuple[GoogleAccount, str]:
    query = (
        db.query(GoogleAccount)
        .filter(
            GoogleAccount.user_id == user.id,
            GoogleAccount.is_connected.is_(True),
        )
        .order_by(GoogleAccount.created_at.asc())
    )
    if google_account_id:
        account = query.filter(GoogleAccount.id == google_account_id).first()
        if not account:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No connected Google account found.",
            )
    else:
        accounts = query.all()
        if not accounts:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No connected Google account found.",
            )
        account = next(
            (
                acc
                for acc in accounts
                if acc.oauth_token
                and SHEETS_READONLY_SCOPE in acc.oauth_token.scopes.split(" ")
            ),
            accounts[0],
        )

    granted_scopes = account.oauth_token.scopes.split(" ") if account.oauth_token else []
    if SHEETS_READONLY_SCOPE not in granted_scopes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Google Sheets read permission was not granted. "
                "Reconnect your Google account with Google Sheets access enabled."
            ),
        )

    try:
        access_token = oauth_service.get_valid_access_token(db=db, account=account)
    except (OAuthConfigurationError, OAuthFlowError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    return account, access_token


@router.get("/lists", response_model=list[ContactListSummary])
def list_contact_lists(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ContactListSummary]:
    """List all contact lists owned by the authenticated user."""
    lists = (
        db.query(ContactList)
        .filter(ContactList.user_id == current_user.id)
        .order_by(ContactList.created_at.desc())
        .all()
    )
    return [_serialize_contact_list(db, item) for item in lists]


@router.post("/lists", response_model=ContactListSummary, status_code=status.HTTP_201_CREATED)
def create_contact_list(
    payload: CreateContactListRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContactListSummary:
    """Create a new empty contact list."""
    contact_list = ContactList(
        user_id=current_user.id,
        name=payload.name.strip(),
        source_type="manual",
        source_metadata={},
    )
    db.add(contact_list)
    db.commit()
    db.refresh(contact_list)
    return _serialize_contact_list(db, contact_list)


@router.get("/lists/{list_id}", response_model=ContactListDetailResponse)
def get_contact_list_detail(
    list_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContactListDetailResponse:
    """Get metadata and paginated contacts for a contact list."""
    contact_list = _get_owned_list(db, current_user.id, list_id)
    summary = _serialize_contact_list(db, contact_list)
    contacts = (
        db.query(Contact)
        .filter(Contact.contact_list_id == contact_list.id)
        .order_by(Contact.created_at.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    custom_keys: set[str] = set()
    for c in contacts:
        if isinstance(c.custom_fields, dict):
            custom_keys.update(str(k) for k in c.custom_fields.keys())
    available_fields = ["email", "first_name", "last_name", "company", *sorted(custom_keys)]

    return ContactListDetailResponse(
        contact_list=summary,
        contacts=[
            ContactSummary(
                id=c.id,
                email=c.email,
                first_name=c.first_name,
                last_name=c.last_name,
                company=c.company,
                custom_fields=c.custom_fields or {},
                validation_status=c.validation_status,
            )
            for c in contacts
        ],
        total_contacts=summary.contact_count,
        available_fields=available_fields,
    )


@router.delete("/lists/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact_list(
    list_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a contact list and all of its contacts."""
    contact_list = _get_owned_list(db, current_user.id, list_id)
    db.delete(contact_list)
    db.commit()


@router.post("/import/csv", response_model=ImportContactsResponse)
async def import_csv_contacts(
    file: UploadFile = File(...),
    list_name: str | None = Form(default=None),
    contact_list_id: str | None = Form(default=None),
    column_mapping: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ImportContactsResponse:
    """Upload a CSV file, validate emails, deduplicate, and import contacts."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Empty CSV file.")
    if len(raw_bytes) > MAX_CSV_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="CSV file exceeds 5 MB limit.",
        )

    parsed_mapping: dict[str, str] | None = None
    if column_mapping:
        try:
            decoded = json.loads(column_mapping)
            if not isinstance(decoded, dict):
                raise ValueError("column_mapping must be a JSON object.")
            parsed_mapping = {str(k): str(v) for k, v in decoded.items()}
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid column_mapping JSON: {exc}",
            ) from exc

    try:
        headers, rows = parse_csv_bytes(raw_bytes)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    resolved_name = list_name or (file.filename.rsplit(".", 1)[0] if file.filename else "CSV Import")
    target_list = _resolve_target_list(
        db=db,
        user=current_user,
        contact_list_id=contact_list_id,
        list_name=resolved_name,
        source_type="csv",
        source_metadata={"filename": file.filename or "upload.csv"},
    )

    try:
        result = import_rows_into_list(
            db=db,
            user_id=current_user.id,
            contact_list=target_list,
            headers=headers,
            rows=rows,
            column_mapping=parsed_mapping,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return ImportContactsResponse(
        contact_list=_serialize_contact_list(db, result.contact_list),
        total_rows=result.total_rows,
        imported_count=result.imported_count,
        duplicate_count=result.duplicate_count,
        invalid_count=result.invalid_count,
        detected_headers=result.detected_headers,
        applied_mapping=result.applied_mapping,
        invalid_rows=result.invalid_rows,
    )


@router.post("/sheets/metadata", response_model=SheetMetadataResponse)
def inspect_google_sheet(
    payload: SheetMetadataRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> SheetMetadataResponse:
    """Inspect worksheet tabs, headers, and sample rows for a Google Spreadsheet."""
    try:
        spreadsheet_id = extract_spreadsheet_id(payload.spreadsheet_id_or_url)
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    _, access_token = _get_sheets_access_token(
        db=db,
        user=current_user,
        google_account_id=payload.google_account_id,
        oauth_service=oauth_service,
    )

    try:
        title, tabs = fetch_spreadsheet_metadata(
            access_token=access_token,
            spreadsheet_id=spreadsheet_id,
        )
        selected_sheet = payload.sheet_name or tabs[0].title
        headers, rows = fetch_sheet_rows(
            access_token=access_token,
            spreadsheet_id=spreadsheet_id,
            sheet_name=selected_sheet,
        )
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return SheetMetadataResponse(
        spreadsheet_id=spreadsheet_id,
        title=title,
        sheets=tabs,
        selected_sheet=selected_sheet,
        headers=headers,
        suggested_mapping=suggest_column_mapping(headers),
        sample_rows=rows[:5],
    )


@router.post("/import/sheets", response_model=ImportContactsResponse)
def import_google_sheet_contacts(
    payload: GoogleSheetsImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    oauth_service: GoogleOAuthService = Depends(get_oauth_service),
) -> ImportContactsResponse:
    """Import contacts from a Google Spreadsheet worksheet into a contact list."""
    try:
        spreadsheet_id = extract_spreadsheet_id(payload.spreadsheet_id_or_url)
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    _, access_token = _get_sheets_access_token(
        db=db,
        user=current_user,
        google_account_id=payload.google_account_id,
        oauth_service=oauth_service,
    )

    try:
        title, tabs = fetch_spreadsheet_metadata(
            access_token=access_token,
            spreadsheet_id=spreadsheet_id,
        )
        selected_sheet = payload.sheet_name or tabs[0].title
        headers, rows = fetch_sheet_rows(
            access_token=access_token,
            spreadsheet_id=spreadsheet_id,
            sheet_name=selected_sheet,
        )
    except GoogleSheetsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    resolved_name = payload.list_name or f"{title} ({selected_sheet})"
    target_list = _resolve_target_list(
        db=db,
        user=current_user,
        contact_list_id=payload.contact_list_id,
        list_name=resolved_name,
        source_type="google_sheets",
        source_metadata={
            "spreadsheet_id": spreadsheet_id,
            "spreadsheet_title": title,
            "sheet_name": selected_sheet,
        },
    )

    try:
        result = import_rows_into_list(
            db=db,
            user_id=current_user.id,
            contact_list=target_list,
            headers=headers,
            rows=rows,
            column_mapping=payload.column_mapping,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return ImportContactsResponse(
        contact_list=_serialize_contact_list(db, result.contact_list),
        total_rows=result.total_rows,
        imported_count=result.imported_count,
        duplicate_count=result.duplicate_count,
        invalid_count=result.invalid_count,
        detected_headers=result.detected_headers,
        applied_mapping=result.applied_mapping,
        invalid_rows=result.invalid_rows,
    )
