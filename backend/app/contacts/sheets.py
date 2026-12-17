"""Google Sheets API v4 reader for importing worksheet rows as contacts."""

import re
from urllib.parse import quote

import httpx

from app.contacts.schemas import SheetTabInfo

SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
SHEET_ID_PATTERN = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")


class GoogleSheetsError(RuntimeError):
    """Raised when spreadsheet ID parsing or Google Sheets API call fails."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def extract_spreadsheet_id(spreadsheet_id_or_url: str) -> str:
    """Accept either a Google Sheets URL or a bare spreadsheet ID."""
    value = spreadsheet_id_or_url.strip()
    match = SHEET_ID_PATTERN.search(value)
    if match:
        return match.group(1)
    if re.fullmatch(r"[a-zA-Z0-9-_]{10,}", value):
        return value
    raise GoogleSheetsError("Invalid Google Spreadsheet ID or URL.", status_code=422)


def fetch_spreadsheet_metadata(
    access_token: str,
    spreadsheet_id: str,
    http_client: httpx.Client | None = None,
) -> tuple[str, list[SheetTabInfo]]:
    """Fetch spreadsheet title and worksheet tabs from Google Sheets API."""
    url = f"{SHEETS_API_BASE}/{spreadsheet_id}"
    params = {"fields": "properties.title,sheets.properties(sheetId,title)"}

    close_client = http_client is None
    client = http_client or httpx.Client(timeout=15.0)
    try:
        resp = client.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {access_token}"},
        )
    except httpx.HTTPError as exc:
        raise GoogleSheetsError(f"Failed to contact Google Sheets API: {exc}", status_code=502)
    finally:
        if close_client:
            client.close()

    if resp.status_code != 200:
        raise GoogleSheetsError(
            _extract_sheets_error(resp),
            status_code=resp.status_code if resp.status_code in (401, 403, 404) else 502,
        )

    payload = resp.json()
    title = str(payload.get("properties", {}).get("title") or "Untitled Spreadsheet")
    tabs: list[SheetTabInfo] = []
    for item in payload.get("sheets", []):
        props = item.get("properties", {})
        tab_title = props.get("title")
        if tab_title:
            tabs.append(
                SheetTabInfo(
                    sheet_id=int(props.get("sheetId", 0)),
                    title=str(tab_title),
                )
            )
    if not tabs:
        raise GoogleSheetsError("Spreadsheet contains no readable worksheets.", status_code=422)
    return title, tabs


def fetch_sheet_rows(
    access_token: str,
    spreadsheet_id: str,
    sheet_name: str,
    http_client: httpx.Client | None = None,
) -> tuple[list[str], list[dict[str, str]]]:
    """Read header row and data rows from a worksheet tab."""
    escaped_tab = sheet_name.replace("'", "''")
    range_ref = quote(f"'{escaped_tab}'", safe="")
    url = f"{SHEETS_API_BASE}/{spreadsheet_id}/values/{range_ref}"

    close_client = http_client is None
    client = http_client or httpx.Client(timeout=20.0)
    try:
        resp = client.get(
            url,
            params={"majorDimension": "ROWS", "valueRenderOption": "FORMATTED_VALUE"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
    except httpx.HTTPError as exc:
        raise GoogleSheetsError(f"Failed to read Google Sheet values: {exc}", status_code=502)
    finally:
        if close_client:
            client.close()

    if resp.status_code != 200:
        raise GoogleSheetsError(
            _extract_sheets_error(resp),
            status_code=resp.status_code if resp.status_code in (401, 403, 404) else 502,
        )

    values = resp.json().get("values", [])
    if not values:
        raise GoogleSheetsError("Selected worksheet is empty.", status_code=422)

    raw_headers = [str(cell).strip() for cell in values[0]]
    headers = [h for h in raw_headers if h]
    if not headers:
        raise GoogleSheetsError("Selected worksheet has an empty header row.", status_code=422)

    rows: list[dict[str, str]] = []
    for raw_row in values[1:]:
        row_dict: dict[str, str] = {}
        for idx, header in enumerate(raw_headers):
            if not header:
                continue
            cell_val = str(raw_row[idx]).strip() if idx < len(raw_row) else ""
            row_dict[header] = cell_val
        if any(row_dict.values()):
            rows.append(row_dict)

    return headers, rows


def _extract_sheets_error(response: httpx.Response) -> str:
    try:
        err = response.json().get("error", {})
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    except Exception:
        pass
    return response.text or f"Google Sheets API error (HTTP {response.status_code})"
