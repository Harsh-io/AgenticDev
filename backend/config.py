import os
from pathlib import Path

from dotenv import load_dotenv


# ============================================================
# ENVIRONMENT
# ============================================================

load_dotenv()
load_dotenv(Path(__file__).resolve().parent.parent / ".env")


# ============================================================
# GEMINI (Inference Provider)
# ============================================================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()

GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "").strip()
if not GEMINI_FALLBACK_MODEL or GEMINI_FALLBACK_MODEL == GEMINI_MODEL:
    if GEMINI_MODEL == "gemini-2.5-flash":
        GEMINI_FALLBACK_MODEL = "gemini-1.5-flash"
    else:
        GEMINI_FALLBACK_MODEL = "gemini-2.5-flash"

try:
    GEMINI_TIMEOUT_SECONDS = int(os.getenv("GEMINI_TIMEOUT_SECONDS", "60").strip())
except (ValueError, TypeError):
    GEMINI_TIMEOUT_SECONDS = 60

try:
    GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3").strip())
except (ValueError, TypeError):
    GEMINI_MAX_RETRIES = 3


# ============================================================
# FRONTEND
# ============================================================

FRONTEND_ORIGIN = os.getenv(
    "FRONTEND_ORIGIN",
    "http://localhost:5173",
)


# ============================================================
# VALIDATION
# ============================================================

if not GEMINI_API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY is not set. "
        "Please configure GEMINI_API_KEY in your .env file."
    )
