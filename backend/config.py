import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
import yaml


# ============================================================
# ENVIRONMENT & YAML CONFIGURATION
# Precedence: Environment Variable (.env / OS) > config.yaml > Default
# ============================================================

_ROOT_DIR = Path(__file__).resolve().parent.parent
_ROOT_ENV = _ROOT_DIR / ".env"
_BACKEND_ENV = Path(__file__).resolve().parent / ".env"
load_dotenv(_ROOT_ENV)
if _BACKEND_ENV.exists():
    load_dotenv(_BACKEND_ENV)
load_dotenv()


def _load_yaml_config() -> dict[str, Any]:
    yaml_path = _ROOT_DIR / "config.yaml"
    if not yaml_path.exists():
        return {}
    try:
        with yaml_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


_YAML_CONFIG = _load_yaml_config()


def _yaml_get(section: str, key: str, default: Any = None) -> Any:
    sec = _YAML_CONFIG.get(section)
    if isinstance(sec, dict) and sec.get(key) is not None:
        return sec.get(key)
    return default


def _first_env(*names: str, default: str = "") -> str:
    for name in names:
        val = os.getenv(name)
        if val is not None and val.strip():
            return val.strip()
    return default


def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except (ValueError, TypeError):
        return default


# ============================================================
# APP & LOGGING
# ============================================================

LOG_LEVEL = _first_env("LOG_LEVEL", default=str(_yaml_get("logging", "level", "INFO"))).upper()


# ============================================================
# GEMINI (Inference Provider)
# ============================================================

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

_yaml_model_name = str(_yaml_get("model", "name", "gemini-3.8-flash")).strip() or "gemini-3.8-flash"
_yaml_fallback_name = str(_yaml_get("model", "fallback_name", "gemini-3.5-flash-lite")).strip() or "gemini-3.5-flash-lite"
_yaml_timeout = int(_yaml_get("model", "timeout_seconds", 60))
_yaml_max_retries = int(_yaml_get("model", "max_retries", 3))

# Primary and fallback models (exact IDs, environment-driven, no silent replacement)
GEMINI_MODEL = _first_env("GEMINI_MODEL", default=_yaml_model_name)
GEMINI_FALLBACK_MODEL = _first_env("GEMINI_FALLBACK_MODEL", default=_yaml_fallback_name)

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

GEMINI_TIMEOUT_SECONDS = _parse_int_env("GEMINI_TIMEOUT_SECONDS", _yaml_timeout)
GEMINI_MAX_RETRIES = _parse_int_env("GEMINI_MAX_RETRIES", _yaml_max_retries)


# ============================================================
# LANGSMITH (Observability, Tracing, Debugging & Evaluation)
# ============================================================

_yaml_ls_enabled = bool(_yaml_get("observability", "enabled", False))
_yaml_ls_project = str(_yaml_get("observability", "project", "agenticdev")).strip() or "agenticdev"
_yaml_ls_endpoint = (
    str(_yaml_get("observability", "endpoint", "https://api.smith.langchain.com")).strip()
    or "https://api.smith.langchain.com"
)

LANGSMITH_API_KEY = _first_env("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY")
LANGSMITH_PROJECT = _first_env("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT", default=_yaml_ls_project)
LANGSMITH_ENDPOINT = _first_env("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT", default=_yaml_ls_endpoint)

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
    else _yaml_ls_enabled
)
LANGSMITH_VERBOSE = _parse_bool_env(
    "LANGSMITH_VERBOSE",
    default=_parse_bool_env("LANGCHAIN_VERBOSE", default=False),
)


# ============================================================
# SUPABASE (Authentication & JWT Verification)
# ============================================================

SUPABASE_URL = _first_env("SUPABASE_URL", "VITE_SUPABASE_URL").rstrip("/")
SUPABASE_JWT_AUDIENCE = _first_env("SUPABASE_JWT_AUDIENCE", default="authenticated")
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

# Optional backend-only service-role key for durable runtime state
# (workflow_runs, workflow_approvals, workflow_events, github_connections).
# NEVER expose this key to the frontend.
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()


# ============================================================
# WORKFLOW & MEMORY TTL
# ============================================================

APPROVAL_TIMEOUT_SECONDS = _parse_int_env(
    "APPROVAL_TIMEOUT_SECONDS",
    int(_yaml_get("workflow", "approval_timeout_seconds", 300)),
)
APPROVAL_TTL_SECONDS = _parse_int_env("APPROVAL_TTL_SECONDS", 900)
SESSION_TTL_SECONDS = _parse_int_env("SESSION_TTL_SECONDS", 1800)

# Per-user rate limiting for AI runs and GitHub imports
AGENT_RATE_LIMIT_MAX_REQUESTS = _parse_int_env("AGENT_RATE_LIMIT_MAX_REQUESTS", 10)
AGENT_RATE_LIMIT_WINDOW_SECONDS = _parse_int_env("AGENT_RATE_LIMIT_WINDOW_SECONDS", 60)


# ============================================================
# GITHUB OAUTH (Repository Connect & Import)
# ============================================================

GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "").strip()
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "").strip()
GITHUB_REDIRECT_URI = os.getenv("GITHUB_REDIRECT_URI", "").strip()


# ============================================================
# FRONTEND
# ============================================================

_yaml_frontend_origin = (
    str(_yaml_get("frontend", "origin", "http://localhost:5173")).strip()
    or "http://localhost:5173"
)
FRONTEND_ORIGIN = _first_env("FRONTEND_ORIGIN", default=_yaml_frontend_origin)


# ============================================================
# VALIDATION
# ============================================================

if not GEMINI_API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY is not set. "
        "Please configure GEMINI_API_KEY in your .env file."
    )
