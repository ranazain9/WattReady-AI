from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="WATTREADY_", env_file=".env", extra="ignore")

    database_path: Path = Path("data/wattready.sqlite3")
    max_upload_bytes: Annotated[int, Field(ge=9, le=25 * 1024 * 1024)] = 10 * 1024 * 1024
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    operator_token: SecretStr | None = None
    storage_quota_bytes: Annotated[int, Field(gt=0)] = 250 * 1024 * 1024
    upload_timeout_seconds: Annotated[int, Field(ge=1, le=120)] = 20

    automatic_preflight: bool = True

    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: HttpUrl | None = None
    google_login_redirect_uri: HttpUrl | None = None
    google_token_encryption_key: SecretStr | None = None
    google_drive_poll_seconds: Annotated[int, Field(ge=30, le=3600)] = 60
