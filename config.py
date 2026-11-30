from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

load_dotenv(BASE_DIR / ".env")


def _resolve_path(env_key: str, default: str) -> Path:
    raw = os.getenv(env_key, default).strip()
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _get_int(env_key: str, default: int) -> int:
    raw = os.getenv(env_key, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# Database & Assets
DB_PATH: Path = _resolve_path("DB_PATH", "cyberintern.db")
CV_PATH: Path = _resolve_path("CV_PATH", "data/cv.pdf")

# Gmail SMTP Settings
GMAIL_ADDRESS: str = os.getenv("GMAIL_ADDRESS", "").strip()
GMAIL_APP_PASSWORD: str = os.getenv("GMAIL_APP_PASSWORD", "").strip()
SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
SMTP_PORT: int = _get_int("SMTP_PORT", 465)

# Candidate Profile
CANDIDATE_NAME: str = os.getenv("CANDIDATE_NAME", "Cybersecurity Student").strip()
CANDIDATE_PHONE: str = os.getenv("CANDIDATE_PHONE", "").strip()
CANDIDATE_LINKEDIN: str = os.getenv("CANDIDATE_LINKEDIN", "").strip()
CANDIDATE_GITHUB: str = os.getenv("CANDIDATE_GITHUB", "").strip()
CANDIDATE_SKILLS: list[str] = ["Python", "Linux", "Networking", "Web Security"]

# Ollama Configuration
OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate").strip()
OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b").strip()
OLLAMA_TIMEOUT: int = _get_int("OLLAMA_TIMEOUT", 30)

# Safety & Campaign Targets
DAILY_SEND_LIMIT: int = _get_int("DAILY_SEND_LIMIT", 10)
CAIRO_TARGET: int = _get_int("CAIRO_TARGET", 50)
ASSIUT_TARGET: int = _get_int("ASSIUT_TARGET", 50)

# JobSpy Search Configuration
JOBSPY_SEARCH_TERMS: list[str] = [
    "cybersecurity intern",
    "information security intern",
    "SOC analyst intern",
    "penetration testing intern",
    "junior cybersecurity",
]
JOBSPY_LOCATIONS: list[str] = ["Cairo, Egypt", "Egypt"]
JOBSPY_SITES: list[str] = ["linkedin", "indeed"]
JOBSPY_RESULTS_WANTED: int = 20
JOBSPY_HOURS_OLD: int = 720  # 30 days

# Role Title Exclusion Keywords (case-insensitive substring match)
EXCLUDED_TITLE_KEYWORDS: tuple[str, ...] = (
    "senior",
    "lead",
    "manager",
    "principal",
    "architect",
    "5+",
    "3+",
)
