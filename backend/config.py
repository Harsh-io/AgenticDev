import os
from pathlib import Path

from dotenv import load_dotenv


# ============================================================
# ENVIRONMENT
# ============================================================

_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
_BACKEND_ENV = Path(__file__).resolve().parent / ".env"
load_dotenv(_ROOT_ENV)
if _BACKEND_ENV.exists():
    load_dotenv(_BACKEND_ENV)
load_dotenv()


# ============================================================
# GEMINI (Inference Provider)
# ============================================================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

# Primary and fallback models (exact IDs, environment-driven, no silent replacement)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"

GEMINI_FALLBACK_MODEL = (
    os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    or "gemini-3.5-flash-lite"
)

_raw_additional_fallbacks = os.getenv("GEMINI_ADDITIONAL_FALLBACK_MODELS", "").strip()
GEMINI_ADDITIONAL_FALLBACK_MODELS = [
    m.strip() for m in _raw_additional_fallbacks.split(",") if m.strip()
]

# Deduplicated fallback model list driven by configuration
SUPPORTED_FALLBACK_MODELS = list(
    dict.fromkeys(
        m for m in [GEMINI_FALLBACK_MODEL, *GEMINI_ADDITIONAL_FALLBACK_MODELS] if m
    )
)

try:
    GEMINI_TIMEOUT_SECONDS = int(os.getenv("GEMINI_TIMEOUT_SECONDS", "60").strip())
except (ValueError, TypeError):
    GEMINI_TIMEOUT_SECONDS = 60

try:
    GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3").strip())
except (ValueError, TypeError):
    GEMINI_MAX_RETRIES = 3


# ============================================================
# LANGSMITH (Observability, Tracing, Debugging & Evaluation)
# ============================================================

def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _first_env(*names: str, default: str = "") -> str:
    for name in names:
        val = os.getenv(name)
        if val is not None and val.strip():
            return val.strip()
    return default


LANGSMITH_API_KEY = _first_env("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY")
LANGSMITH_PROJECT = _first_env("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT", default="agenticdev")
LANGSMITH_ENDPOINT = _first_env(
    "LANGSMITH_ENDPOINT",
    "LANGCHAIN_ENDPOINT",
    default="https://api.smith.langchain.com",
)
_raw_langsmith_tracing = (
    os.getenv("LANGSMITH_TRACING")
    if os.getenv("LANGSMITH_TRACING") is not None
    else os.getenv("LANGSMITH_TRACING_V2")
    if os.getenv("LANGSMITH_TRACING_V2") is not None
    else os.getenv("LANGCHAIN_TRACING_V2")
)
LANGSMITH_TRACING = (
    _raw_langsmith_tracing.strip().lower() in ("1", "true", "yes", "on")
    if _raw_langsmith_tracing is not None
    else False
)
LANGSMITH_VERBOSE = _parse_bool_env(
    "LANGSMITH_VERBOSE",
    default=_parse_bool_env("LANGCHAIN_VERBOSE", default=False),
)


# ============================================================
# SUPABASE (Authentication & JWT Verification)
# ============================================================

SUPABASE_URL = _first_env("SUPABASE_URL", "VITE_SUPABASE_URL").rstrip("/")
SUPABASE_JWT_AUDIENCE = os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated").strip() or "authenticated"
SUPABASE_JWT_ISSUER = (
    os.getenv("SUPABASE_JWT_ISSUER", "").strip().rstrip("/")
    or (f"{SUPABASE_URL}/auth/v1" if SUPABASE_URL else "")
)
SUPABASE_JWKS_URL = (
    os.getenv("SUPABASE_JWKS_URL", "").strip()
    or (f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json" if SUPABASE_URL else "")
)
# Optional legacy HS256 secret (only needed if a project uses symmetric HS256 instead of JWKS).
# Never expose this value to the frontend.
SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET", "").strip()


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
