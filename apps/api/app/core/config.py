from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    APP_NAME: str = "FlowForge"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://flowforge:flowforge@localhost:5432/flowforge"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    QUEUE_NAME: str = "flowforge:jobs"
    JOB_RESULT_TTL: int = 86400 * 7  # 7 days

    # Auth
    SECRET_KEY: str = "change-me-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24h

    # Worker
    WORKER_HEARTBEAT_INTERVAL: int = 5  # seconds
    WORKER_HEARTBEAT_TTL: int = 30  # seconds — dead if no heartbeat
    JOB_DEFAULT_TIMEOUT: int = 300  # seconds

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"


settings = Settings()
