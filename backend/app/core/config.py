from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The single .env file lives at the repository root (one level above backend/).
ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"

DEV_MOCK_PROVIDER_SECRET = "dev-mock-provider-secret-change-me"  # noqa: S105 - dev only
DEV_OTP_SECRET = "dev-otp-secret-change-me-please"  # noqa: S105 - dev only


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV, extra="ignore")

    database_url: str = "postgresql+psycopg://ledger:ledger@localhost:5432/ledger"
    test_database_url: str = "postgresql+psycopg://ledger:ledger@localhost:5432/ledger_test"

    jwt_secret: str = Field(min_length=16)
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 60

    cors_origins: str = "http://localhost:3000"

    # "development" | "test" | "production"
    app_env: str = "development"

    # Payments (Phase 003): shared HMAC secret of the mocked mobile-money provider.
    mock_provider_secret: str = Field(default=DEV_MOCK_PROVIDER_SECRET, min_length=16)
    payment_simulator_enabled: bool = True

    # Chama (Phase 007): HMAC key for stored one-time approval codes.
    otp_secret: str = Field(default=DEV_OTP_SECRET, min_length=16)

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def simulator_enabled(self) -> bool:
        """The dev payment simulator can never run in production."""
        return self.payment_simulator_enabled and not self.is_production

    @model_validator(mode="after")
    def _no_dev_secret_in_production(self) -> "Settings":
        if self.is_production and self.mock_provider_secret == DEV_MOCK_PROVIDER_SECRET:
            raise ValueError("MOCK_PROVIDER_SECRET must be set in production")
        if self.is_production and self.otp_secret == DEV_OTP_SECRET:
            raise ValueError("OTP_SECRET must be set in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
