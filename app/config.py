from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    app_name = os.getenv("APP_NAME", "Twiggy Genie")
    environment = os.getenv("ENVIRONMENT", "development")
    database_url = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'twiggy.db'}")
    jwt_secret = os.getenv("JWT_SECRET", "dev-only-change-this-secret-before-deploying")
    token_ttl_seconds = int(os.getenv("TOKEN_TTL_SECONDS", str(60 * 60 * 24 * 7)))
    confirmation_ttl_seconds = int(os.getenv("CONFIRMATION_TTL_SECONDS", "300"))
    high_value_threshold = int(os.getenv("HIGH_VALUE_THRESHOLD", "2000"))
    order_stage_seconds = int(os.getenv("ORDER_STAGE_SECONDS", "20"))
    allowed_origins = [x.strip() for x in os.getenv("ALLOWED_ORIGINS", "*").split(",") if x.strip()]
    # MCP Origin validation is stricter than general browser CORS. Empty means same-origin only.
    mcp_allowed_origins = [x.strip() for x in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if x.strip()]
    seed_on_start = _bool("SEED_ON_START", True)
    ai_provider = os.getenv("AI_PROVIDER", "none")
    ai_base_url = os.getenv("AI_BASE_URL", "")
    ai_api_key = os.getenv("AI_API_KEY", "")
    ai_model = os.getenv("AI_MODEL", "")
    ai_timeout_seconds = float(os.getenv("AI_TIMEOUT_SECONDS", "8"))


settings = Settings()
