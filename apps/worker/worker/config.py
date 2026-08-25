from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    REDIS_URL: str = "redis://localhost:6379/0"
    QUEUE_NAME: str = "flowforge:jobs"

    # Internal API base — worker calls this to report status + logs
    API_BASE_URL: str = "http://api:8000"

    # Worker identity
    WORKER_ID: str = "worker-01"
    WORKER_CONCURRENCY: int = 4

    # Heartbeat
    WORKER_HEARTBEAT_INTERVAL: int = 5   # send every N seconds
    WORKER_HEARTBEAT_TTL: int = 30       # dead if no heartbeat within N seconds

    # Polling
    POLL_TIMEOUT: int = 5  # BRPOP block timeout seconds


settings = WorkerSettings()
