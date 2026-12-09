from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = (PROJECT_ROOT / "data" / "hospital_insight.db").as_posix()


class Settings(BaseSettings):
    APP_NAME: str = "Hospital Insight"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    HOSPITAL_DISPLAY_NAME: str = "本院"

    DATABASE_URL: str = f"sqlite:///{DEFAULT_DB_PATH}"

    JWT_SECRET_KEY: str = "hospital-insight-local-dev-secret-change-in-production-2026"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Reserved integration switches (all disabled in current phase)
    AUTO_SEED_DEMO: bool = True
    HIS_ADAPTER_MODE: str = "mock"
    DINGTALK_ENABLED: bool = False
    AI_PROVIDER_ENABLED: bool = False
    TRACELENS_ENABLED: bool = False

    # Qwen OpenAI-compatible API for smart data import routing (key from env only)
    QWEN_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    QWEN_API_KEY: str = ""
    QWEN_MODEL: str = "qwen-plus"
    QWEN_TIMEOUT_SECONDS: float = 20.0

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.CORS_ORIGINS.split(",") if x.strip()]

    @property
    def db_dialect(self) -> str:
        if self.DATABASE_URL.startswith("postgresql"):
            return "postgresql"
        return "sqlite"


settings = Settings()
