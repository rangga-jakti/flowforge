from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    REDIS_URL: str = "redis://localhost:6379/0"
    QUEUE_NAME: str = "flowforge:jobs"

    # Internal API base. The worker calls this to report status and logs,
    # authenticating with the shared INTERNAL_API_TOKEN header. The same
    # value must be set on the API service.
    API_BASE_URL: str = "http://api:8000"
    INTERNAL_API_TOKEN: str = ""

    # Worker identity
    WORKER_ID: str = "worker-01"
    WORKER_CONCURRENCY: int = 4

    # Heartbeat
    WORKER_HEARTBEAT_INTERVAL: int = 5   # send every N seconds
    WORKER_HEARTBEAT_TTL: int = 30       # dead if no heartbeat within N seconds

    # Polling
    POLL_TIMEOUT: int = 5  # BRPOP block timeout seconds

    @model_validator(mode="after")
    def _validate_internal_token(self) -> "WorkerSettings":
        if self.ENVIRONMENT == "production" and len(self.INTERNAL_API_TOKEN) < 32:
            raise ValueError(
                "Refusing to start in production: INTERNAL_API_TOKEN is "
                "missing or shorter than 32 characters"
            )
        return self


settings = WorkerSettings()


def internal_headers() -> dict[str, str]:
    """Header the worker sends on every call to the internal API."""
    if settings.INTERNAL_API_TOKEN:
        return {"X-Internal-Token": settings.INTERNAL_API_TOKEN}
    return {}
