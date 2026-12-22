import secrets as _secrets

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that have appeared in examples or older defaults. They are public
# knowledge, so they must never be accepted as real secrets in production.
_KNOWN_WEAK_SECRETS = {
    "",
    "change-me",
    "change-me-in-production",
    "change-me-before-going-to-production",
    "local-dev-secret-change-in-prod",
    "test-secret-key-not-for-production",
    "test-internal-token-not-for-production",
    "replace-with-a-long-random-string",
    "secret",
    "changeme",
    "flowforge",
}

# Substrings that mark a DATABASE_URL as still carrying a default or
# placeholder password.
_KNOWN_WEAK_DATABASE_MARKERS = (
    ":flowforge@",
    "replace-with",
    "change-me",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    APP_NAME: str = "FlowForge"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    # Database. No default: the URL embeds a password, so it must come
    # from the environment (see .env.example at the repository root).
    DATABASE_URL: str = ""

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    QUEUE_NAME: str = "flowforge:jobs"
    JOB_RESULT_TTL: int = 86400 * 7  # 7 days

    # Auth. No defaults: set SECRET_KEY and INTERNAL_API_TOKEN in the
    # environment. Outside production an empty SECRET_KEY falls back to
    # an ephemeral per-process key so local runs still work; tokens then
    # stop validating on restart, which is fine for development only.
    SECRET_KEY: str = ""
    INTERNAL_API_TOKEN: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24h

    # CORS. Comma-separated list of exact origins, for example
    # "https://app.example.com,http://localhost:5173". Empty means no
    # cross-origin browser access. A wildcard is rejected because the
    # API uses credentialed requests.
    CORS_ALLOWED_ORIGINS: str = ""

    # Worker
    WORKER_HEARTBEAT_INTERVAL: int = 5  # seconds
    WORKER_HEARTBEAT_TTL: int = 30  # seconds, dead if no heartbeat
    JOB_DEFAULT_TIMEOUT: int = 300  # seconds

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def cors_allowed_origins(self) -> list[str]:
        origins = [
            origin.strip()
            for origin in self.CORS_ALLOWED_ORIGINS.split(",")
            if origin.strip()
        ]
        if "*" in origins:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must list exact origins; "
                "a wildcard is not allowed with credentialed requests."
            )
        return origins

    @model_validator(mode="after")
    def _validate_secrets(self) -> "Settings":
        # Validate the CORS value eagerly so a wildcard fails at startup
        # instead of on the first request.
        _ = self.cors_allowed_origins

        if not self.is_production:
            if not self.SECRET_KEY:
                self.SECRET_KEY = _secrets.token_urlsafe(48)
            return self

        problems: list[str] = []
        if self.SECRET_KEY in _KNOWN_WEAK_SECRETS or len(self.SECRET_KEY) < 32:
            problems.append(
                "SECRET_KEY is missing, a known default, or shorter than "
                "32 characters"
            )
        if not self.DATABASE_URL or any(
            marker in self.DATABASE_URL
            for marker in _KNOWN_WEAK_DATABASE_MARKERS
        ):
            problems.append(
                "DATABASE_URL is missing or still uses a default or "
                "placeholder password"
            )
        if (
            self.INTERNAL_API_TOKEN in _KNOWN_WEAK_SECRETS
            or len(self.INTERNAL_API_TOKEN) < 32
        ):
            problems.append(
                "INTERNAL_API_TOKEN is missing, a known default, or "
                "shorter than 32 characters"
            )
        if self.DEBUG:
            problems.append("DEBUG must be false in production")

        if problems:
            raise ValueError(
                "Refusing to start in production: " + "; ".join(problems)
            )
        return self


settings = Settings()
