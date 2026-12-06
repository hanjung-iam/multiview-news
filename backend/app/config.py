from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str
    supabase_url: str
    anthropic_api_key: str
    claude_model: str = "claude-opus-5-5"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    ingest_secret: str
    frontend_origin: str = "http://localhost:3000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
