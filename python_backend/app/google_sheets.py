import json
import logging
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import BASE_DIR, settings

logger = logging.getLogger("aptitude.google_sheets")

HEADERS: List[str] = [
    "Student ID",
    "College Name",
    "Name",
    "Degree",
    "Department",
    "Email",
    "Phone Number",
    "Programming Proficiency",
    "Created At",
    "Updated At",
    "Synced At (UTC)",
]

_sheet_lock = threading.Lock()
_cached_worksheet: Any = None


def _resolve_credentials_path() -> Path:
    cred_path = Path(settings.google_sheets_credentials_file)
    if not cred_path.is_absolute():
        cred_path = (BASE_DIR / cred_path).resolve()
    return cred_path


def _get_worksheet() -> Optional[Any]:
    global _cached_worksheet
    if _cached_worksheet is not None:
        return _cached_worksheet

    if not settings.google_sheets_enabled:
        return None

    if not settings.google_sheets_spreadsheet_id:
        logger.warning("GOOGLE_SHEETS_ENABLED is true, but GOOGLE_SHEETS_SPREADSHEET_ID is empty.")
        return None

    cred_path = _resolve_credentials_path()
    if not cred_path.exists():
        logger.warning("Google service account file not found at %s", cred_path)
        return None

    import gspread
    from google.oauth2.service_account import Credentials

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    credentials = Credentials.from_service_account_file(str(cred_path), scopes=scopes)
    client = gspread.authorize(credentials)
    spreadsheet = client.open_by_key(settings.google_sheets_spreadsheet_id)

    try:
        worksheet = spreadsheet.worksheet(settings.google_sheets_worksheet_name)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=settings.google_sheets_worksheet_name,
            rows=1000,
            cols=len(HEADERS),
        )

    first_row = worksheet.row_values(1)
    if not first_row:
        worksheet.update(values=[HEADERS], range_name="A1")

    _cached_worksheet = worksheet
    return worksheet


def _post_to_webhook(payload: Dict[str, Any]) -> bool:
    url = settings.google_sheets_webhook_url
    if not url:
        return False
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return 200 <= resp.status < 300


def sync_student_to_sheets(student: Dict[str, Any]) -> bool:
    """
    Saves or updates a student's initial setup details in Google Sheets.
    Supports either:
      1. Google Apps Script Web App URL (GOOGLE_SHEETS_WEBHOOK_URL) — no Cloud setup needed
      2. Google Service Account (GOOGLE_SHEETS_ENABLED=true + JSON key)
    Designed to run in a FastAPI BackgroundTask so student login stays fast.
    """
    email = (student.get("email") or "").strip().lower()
    if not email:
        return False

    synced_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    row_values = [
        student.get("id", ""),
        student.get("collegeName", ""),
        student.get("name", ""),
        student.get("degree", ""),
        student.get("department", ""),
        email,
        student.get("phoneNumber", ""),
        student.get("programmingProficiency", ""),
        student.get("createdAt", ""),
        student.get("updatedAt", ""),
        synced_at,
    ]

    # Option 1: Google Apps Script Webhook URL (preferred if set)
    if settings.google_sheets_webhook_url:
        try:
            payload = {
                "studentId": student.get("id", ""),
                "collegeName": student.get("collegeName", ""),
                "name": student.get("name", ""),
                "degree": student.get("degree", ""),
                "department": student.get("department", ""),
                "email": email,
                "phoneNumber": student.get("phoneNumber", ""),
                "programmingProficiency": student.get("programmingProficiency", ""),
                "createdAt": student.get("createdAt", ""),
                "updatedAt": student.get("updatedAt", ""),
                "syncedAt": synced_at,
            }
            return _post_to_webhook(payload)
        except Exception as exc:
            logger.exception("Failed to sync student %s via Apps Script webhook: %s", email, exc)
            return False

    # Option 2: Google Service Account via gspread
    if not settings.google_sheets_enabled:
        return False

    with _sheet_lock:
        try:
            worksheet = _get_worksheet()
            if worksheet is None:
                return False

            # Email is column F (index 6, 1-based)
            existing_emails = worksheet.col_values(6)
            target_row_idx: Optional[int] = None
            for idx, cell_val in enumerate(existing_emails[1:], start=2):
                if (cell_val or "").strip().lower() == email:
                    target_row_idx = idx
                    break

            if target_row_idx is not None:
                worksheet.update(
                    values=[row_values],
                    range_name=f"A{target_row_idx}:K{target_row_idx}",
                )
            else:
                worksheet.append_row(row_values, value_input_option="USER_ENTERED")

            return True
        except Exception as exc:
            # Reset cached handle so next call re-authorizes if token/session expired
            global _cached_worksheet
            _cached_worksheet = None
            logger.exception("Failed to sync student %s to Google Sheets: %s", email, exc)
            return False
