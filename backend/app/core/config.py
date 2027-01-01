from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        case_sensitive=False,
    )

    PROJECT_NAME: str = "RADIO API"
    ENVIRONMENT: str = "production"
    API_V1_STR: str = "/api/v1"
    TZ: str = "UTC"

    # PostgreSQL
    POSTGRES_USER: str = "radio_user"
    POSTGRES_PASSWORD: str = "change_this_secret_postgres_password"
    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "radio_db"

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@"
            f"{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # Redis
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: Optional[str] = None

    @property
    def REDIS_URL(self) -> str:
        if self.REDIS_PASSWORD and self.REDIS_PASSWORD.strip():
            return f"redis://:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}/0"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/0"

    # Backend
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8080
    SECRET_KEY: str = "default_secret_key"
    LIQUIDSOAP_API_TOKEN: str = ""
    ADMIN_TOKEN: str = ""
    BETA_ACCESS_PASSWORD: Optional[str] = None
    CORS_ORIGINS: str = "https://radio-zero-beta.tail93200f.ts.net,http://localhost:3000,http://127.0.0.1:3000"

    # Icecast
    ICECAST_HOST: str = "icecast"
    ICECAST_PORT: int = 8000
    ICECAST_SOURCE_PASSWORD: str = "hackme_source"
    ICECAST_ADMIN_USER: str = "admin"
    ICECAST_ADMIN_PASSWORD: str = "hackme_admin"
    ICECAST_MOUNT: str = "/live.opus"

    # Liquidsoap Harbor
    LIQUIDSOAP_HARBOR_PORT: int = 8005
    LIQUIDSOAP_HARBOR_USER: str = "live_dj"
    LIQUIDSOAP_HARBOR_PASSWORD: str = "change_this_harbor_dj_password"

    # YouTube Stream
    YOUTUBE_RTMP_URL: str = "rtmp://a.rtmp.youtube.com/live2"
    YOUTUBE_STREAM_KEY: str = ""

    # Media
    MEDIA_ROOT: str = "/media"


settings = Settings()
