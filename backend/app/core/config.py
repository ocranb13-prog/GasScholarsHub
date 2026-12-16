import logging
import re
from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger("gsh.config")

_DEV_ORIGINS = ["http://localhost:5500", "http://127.0.0.1:5500"]
_HTTPS_ORIGIN = re.compile(r"^https://[a-z0-9.-]+(:\d+)?$", re.IGNORECASE)


class ConfigError(RuntimeError):
    """Raised at startup when the environment is unsafe or incomplete."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SECURE BY DEFAULT: anything other than ENV=development is treated as production
    # (API docs off, strict CORS, HSTS, CSP, startup validation).
    env: str = "production"
    firebase_project_id: str

    # Only needed if the website is served from a DIFFERENT origin than the API. When the API serves the
    # website itself (the default deployment) leave empty: no cross-origin access is allowed at all.
    allowed_origins: str = ""
    # Optional override for the website folder (auto-detected in the repo and Docker layouts).
    frontend_dir: str = ""
    # Number of trusted reverse proxies in front of the app. Cloud Run = 1.
    trusted_proxy_hops: int = 1
    global_rate_limit_per_minute: int = 240

    arkesel_api_key: str = ""
    arkesel_sender_id: str = "GasSchHub"
    otp_expiry_minutes: int = 5
    otp_length: int = 6
    otp_max_requests_per_hour: int = 5
    otp_max_verify_attempts_per_hour: int = 10

    paystack_secret_key: str = ""

    # Fernet key used to encrypt station bank / mobile-money numbers at rest.
    payout_encryption_key: str = ""

    @property
    def is_development(self) -> bool:
        return self.env.strip().lower() == "development"

    @property
    def is_production(self) -> bool:
        return not self.is_development

    @property
    def origins_list(self) -> list[str]:
        origins = [o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()]
        if not origins and self.is_development:
            return list(_DEV_ORIGINS)
        return origins


def validate_settings(s: Settings) -> None:
    """Fail fast on unsafe or missing configuration. Called once at startup."""
    problems: list[str] = []

    if s.payout_encryption_key:
        try:
            Fernet(s.payout_encryption_key.encode())
        except Exception:
            problems.append("PAYOUT_ENCRYPTION_KEY is not a valid Fernet key (generate one with Fernet.generate_key()).")
    elif s.is_production:
        problems.append("PAYOUT_ENCRYPTION_KEY is required in production.")

    if s.is_production:
        for origin in s.origins_list:
            if origin == "*" or not _HTTPS_ORIGIN.match(origin):
                problems.append(f"ALLOWED_ORIGINS entry '{origin}' must be an https:// origin with no path or wildcard.")
    else:
        log.warning("Running in DEVELOPMENT mode: API docs are enabled. Never deploy with ENV=development.")

    if not 0 <= s.trusted_proxy_hops <= 5:
        problems.append("TRUSTED_PROXY_HOPS must be between 0 and 5.")
    if s.global_rate_limit_per_minute < 30:
        problems.append("GLOBAL_RATE_LIMIT_PER_MINUTE must be at least 30.")

    if problems:
        raise ConfigError("Unsafe or incomplete configuration:\n - " + "\n - ".join(problems))

    if not s.arkesel_api_key:
        log.warning("ARKESEL_API_KEY is not set: customer OTP and SMS will return 503.")
    if not s.paystack_secret_key:
        log.warning("PAYSTACK_SECRET_KEY is not set: station approval and payments will return 503.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
