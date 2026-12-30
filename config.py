"""Application configuration for Ather SmartRide (Phase 2)."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"


def _load_dotenv(dotenv_path: Path) -> None:
    """Minimal stdlib .env loader that never overrides existing OS env vars."""
    if not dotenv_path.is_file():
        return
    try:
        for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key and (key not in os.environ or not os.environ[key].strip()):
                os.environ[key] = value
    except OSError:
        pass


_load_dotenv(BASE_DIR / ".env")


class Config:
    """Default configuration for local Phase 2 development."""

    APP_NAME = "Ather SmartRide"
    APP_VERSION = "0.2.0-phase2"
    APP_PHASE = "Phase 2 — AI Scooter Assistant (Gemini API)"
    SECRET_KEY = os.environ.get(
        "SMARTRIDE_SECRET_KEY", "dev-smartride-phase2-change-in-production"
    )
    DATABASE_PATH = os.environ.get(
        "SMARTRIDE_DB_PATH", str(INSTANCE_DIR / "smartride.db")
    )
    DEMO_MODE = True
    JSON_SORT_KEYS = False
    DEBUG = os.environ.get("FLASK_DEBUG", "1") == "1"

    # Gemini API settings (loaded strictly from environment variables)
    GEMINI_API_KEY = (
        os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    ).strip()
    GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
    try:
        GEMINI_TIMEOUT_SECONDS = max(5, min(90, int(os.environ.get("GEMINI_TIMEOUT_SECONDS", "25"))))
    except ValueError:
        GEMINI_TIMEOUT_SECONDS = 25
    GEMINI_MAX_HISTORY_TURNS = 12
