from pathlib import Path
from typing import Literal
from sqlalchemy import URL
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    # DB
    DB_NAME: str = Field(validation_alias=AliasChoices("DB_NAME", "LAVR_DB_NAME"))
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = Field(5432, validation_alias=AliasChoices("DB_PORT", "DB_PORT_EXTERNAL"))
    DB_USER: str = Field(validation_alias=AliasChoices("DB_USER", "POSTGRES_USER"))
    DB_PASS: str = Field(validation_alias=AliasChoices("DB_PASS", "POSTGRES_PASSWORD"))
    # SMTP
    SMTP_HOST: str = ""
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    # JWT
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int
    # VK
    VK_TOKEN: str = ""
    VK_PEER_ID: int = 0
    VK_API_VERSION: str = "5.199"
    VK_GROUP_ID: int = 0
    # OTHER
    MODE: Literal["test", "local", "dev", "prod"] = "local"
    ENABLE_DOCS: bool = False
    ENABLE_DIAGNOSTICS: bool = False
    DEMO_ROLE_REGISTRATION: bool = False
    BIND_ADDRESS: str = "0.0.0.0"
    LOAD_SEARCH_MODELS: bool = True
    RAG_MODEL_BUDGET_SECONDS: float = Field(default=30, ge=1, le=120)
    SUPPORT_MODEL_TIMEOUT_SECONDS: float = Field(default=45, ge=1, le=120)
    CORS_ORIGINS: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    AUTH_COOKIE_SECURE: bool = False
    AUTH_TRUSTED_ORIGINS: list[str] = [
        "http://localhost:18081",
        "http://localhost:5173",
    ]
    model_config = SettingsConfigDict(
        env_file=(BASE_DIR.parent / ".env", BASE_DIR / ".env"),
        env_file_encoding="utf-8-sig",
        extra="ignore",
    )

    @property
    def DB_URL(self) -> URL:
        return URL.create(
            drivername='postgresql+asyncpg',
            username=self.DB_USER,
            password=self.DB_PASS,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME
        )


settings = Settings()
