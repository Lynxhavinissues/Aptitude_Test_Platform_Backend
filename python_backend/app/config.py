import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)


def _to_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("true", "1", "yes")


class Settings:
    port: int = int(os.getenv("PORT", "8000"))
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-aptitude-jwt-secret-change-in-production")
    jwt_algorithm: str = "HS256"
    jwt_expires_hours: int = int(os.getenv("JWT_EXPIRES_HOURS", "12"))
    db_path: Path = Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "aptitude.db")))
    if not db_path.is_absolute():
        db_path = (BASE_DIR / db_path).resolve()
    host_email: str = os.getenv("HOST_EMAIL", "host@aptitude.local").strip().lower()
    host_password: str = os.getenv("HOST_PASSWORD", "ChangeMe123!")
    host_name: str = os.getenv("HOST_NAME", "Test Host").strip()
    default_test_duration_minutes: int = int(os.getenv("DEFAULT_TEST_DURATION_MINUTES", "90"))
    allow_retakes: bool = _to_bool(os.getenv("ALLOW_RETAKES", "false"))

    # Google Sheets integration for student initial setup info
    google_sheets_webhook_url: str = os.getenv("GOOGLE_SHEETS_WEBHOOK_URL", "").strip()
    google_sheets_enabled: bool = _to_bool(os.getenv("GOOGLE_SHEETS_ENABLED", "false"))
    google_sheets_spreadsheet_id: str = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
    google_sheets_worksheet_name: str = os.getenv("GOOGLE_SHEETS_WORKSHEET_NAME", "Students").strip()
    google_sheets_credentials_file: str = os.getenv(
        "GOOGLE_SHEETS_CREDENTIALS_FILE",
        str(BASE_DIR / "credentials" / "google-service-account.json"),
    ).strip()


settings = Settings()
