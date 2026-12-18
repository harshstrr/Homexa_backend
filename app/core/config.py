from functools import lru_cache
from pathlib import Path

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ImportError:
    from pydantic import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "HOMEXA"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    BOOTSTRAP_ADMIN_SECRET: str | None = None

    STORAGE_ROOT: Path = Path("./homexa_storage")
    TEMP_ROOT: Path = Path("./homexa_temp")
    UPLOAD_TEMP_DIR: Path = Path("./homexa_temp/upload")
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024**3
    UPLOAD_CHUNK_SIZE_BYTES: int = 8 * 1024**2
    CORS_ORIGINS: str = "http://localhost:8081"

    if "SettingsConfigDict" in globals():
        model_config = SettingsConfigDict(
            env_file=".env",
            env_file_encoding="utf-8",
            case_sensitive=True,
            extra="ignore",
        )
    else:
        class Config:
            env_file = ".env"
            env_file_encoding = "utf-8"
            case_sensitive = True
            extra = "ignore"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
