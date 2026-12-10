from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    database_url: str = (
        "postgresql+psycopg://financial_eye:financial_eye_local@127.0.0.1:5432/financial_eye"
    )
    cors_origins: str = "http://localhost:5180"
    # no default: the API refuses to start without a real secret
    jwt_secret: str = ""
    jwt_expire_hours: int = 8

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
