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

    @field_validator("token_pepper")
    @classmethod
    def validate_pepper(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("AEGIS_TOKEN_PEPPER must contain at least 32 characters")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
