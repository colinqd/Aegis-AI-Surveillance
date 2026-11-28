from functools import lru_cache
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AEGIS_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://aegis:aegis@localhost:5432/aegis_edge"
    token_pepper: SecretStr
    enrollment_token_ttl_hours: int = 24
    device_token_ttl_days: int = 90
    max_event_payload_bytes: int = 65536
    recordings_dir: str = "/var/lib/aegis/recordings"
    recordings_mount_path: str = "/var/lib/aegis"
    require_recordings_mount: bool = True
    max_recording_bytes: int = 536870912
    min_recordings_free_bytes: int = 5368709120
    recording_retention_days: int = 30
    recording_deletion_enabled: bool = False
    recording_trash_grace_days: int = 7

    @field_validator("token_pepper")
    @classmethod
    def validate_pepper(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("AEGIS_TOKEN_PEPPER must contain at least 32 characters")
        return value

    @field_validator("recording_retention_days")
    @classmethod
    def validate_retention_days(cls, value: int) -> int:
        if not 1 <= value <= 3650:
            raise ValueError("AEGIS_RECORDING_RETENTION_DAYS must be between 1 and 3650")
        return value

    @field_validator("recording_trash_grace_days")
    @classmethod
    def validate_trash_grace_days(cls, value: int) -> int:
        if not 1 <= value <= 365:
            raise ValueError("AEGIS_RECORDING_TRASH_GRACE_DAYS must be between 1 and 365")
        return value

    @field_validator("max_recording_bytes")
    @classmethod
    def validate_recording_limit(cls, value: int) -> int:
        if value < 1_048_576:
            raise ValueError("AEGIS_MAX_RECORDING_BYTES must be at least 1 MiB")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
