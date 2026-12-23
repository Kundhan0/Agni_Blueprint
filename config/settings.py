"""Central application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings with safe defaults for local development and Docker."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Industrial Blueprint AI"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8001
    API_KEY: str = ""

    DATABASE_URL: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'blueprint_ai.db').as_posix()}"

    STORAGE_BACKEND: str = "local"
    LOCAL_RAW_DIR: Path = PROJECT_ROOT / "data" / "raw"
    LOCAL_PROCESSED_DIR: Path = PROJECT_ROOT / "data" / "processed"
    LOCAL_OUTPUTS_DIR: Path = PROJECT_ROOT / "outputs"

    S3_ENDPOINT_URL: str = "http://localhost:9000"
    S3_ACCESS_KEY: str = "minioadmin"
    S3_SECRET_KEY: str = "minioadmin"
    S3_BUCKET_RAW: str = "blueprints-raw"
    S3_BUCKET_ASSETS: str = "blueprints-assets"

    EVENT_BUS_BACKEND: str = "auto"
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_STREAM_NAME: str = "blueprint_ai:events"
    HAZARD_SERVICE_URL: str = ""
    SAFETY_ZONE_SERVICE_URL: str = ""

    MAX_UPLOAD_MB: int = 100
    ALLOWED_EXTENSIONS: str = "pdf,png,jpg,jpeg,dxf,svg,ifc,dwg"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("LOCAL_RAW_DIR", "LOCAL_PROCESSED_DIR", "LOCAL_OUTPUTS_DIR", mode="before")
    @classmethod
    def _resolve_path(cls, value):
        path = Path(value)
        if not path.is_absolute():
            return (PROJECT_ROOT / path).resolve()
        return path

    @property
    def allowed_extension_set(self) -> set[str]:
        return {ext.strip().lower().lstrip(".") for ext in self.ALLOWED_EXTENSIONS.split(",") if ext.strip()}

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
