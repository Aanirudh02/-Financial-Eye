from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    # the API connects as a role that does not own the tables, so row-level security applies
    database_url: str = (
        "postgresql+psycopg://financial_eye_app:financial_eye_app_local@127.0.0.1:5432/financial_eye"
    )
    # the table owner: migrations and scripts/setup_app_role.py only
    migration_database_url: str = (
        "postgresql+psycopg://financial_eye:financial_eye_local@127.0.0.1:5432/financial_eye"
    )
    cors_origins: str = "http://localhost:5180"
    # "production" turns off /docs and /openapi.json and refuses development defaults at startup
    app_env: str = "development"
    log_level: str = "INFO"
    # send Strict-Transport-Security; only when the API is served over HTTPS
    enable_hsts: bool = False
    # no default: the API refuses to start without a real secret
    jwt_secret: str = ""
    jwt_expire_hours: int = 8
    # Optional. Without a key, explanations and reports use templates and questions are off.
    llm_provider: str = "gemini"
    llm_model: str = ""  # empty: the provider's default (app/ai/client.py)
    # Gemini's Flash alias once took 55 s for a trivial prompt, so allow well above 30 s
    llm_timeout_seconds: float = 90.0
    llm_api_key: str = ""
    # AI calls made for one user in a minute, and for one company in a day
    ai_requests_per_minute: int = 10
    ai_daily_cap_per_company: int = 300

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    def production_problems(self) -> list[str]:
        """What must change before this configuration may run as production."""
        problems = []
        for name in ("database_url", "migration_database_url"):
            if "_local@" in getattr(self, name):
                problems.append(f"{name.upper()} still uses the development password")
        if any(origin.startswith("http://") for origin in self.cors_origin_list):
            problems.append("CORS_ORIGINS has an http:// origin; use https://")
        if not self.cors_origin_list:
            problems.append("CORS_ORIGINS is empty")
        return problems

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
