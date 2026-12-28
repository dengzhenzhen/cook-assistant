"""Server-only configuration. Secrets never appear in API response models."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / '.env', extra='ignore', env_prefix='COOK_')
    database_url: str = f'sqlite+aiosqlite:///{ROOT / ".data" / "cook.db"}'
    development_mode: bool = True
    allow_development_login: bool = False
    jwt_secret: SecretStr = SecretStr('')
    deepseek_api_key: SecretStr = SecretStr('')
    deepseek_base_url: str = 'https://api.deepseek.com'
    deepseek_model: str = 'deepseek-flash'
    ai_provider: Literal['deepseek', 'local'] = 'deepseek'
    local_release_manifest: Path | None = None
    local_base_url: str = 'http://127.0.0.1:8080'
    local_timeout_seconds: float = 30
    local_max_output_tokens: int = 2048
    local_max_concurrency: int = 1
    local_max_queue: int = 8
    cloud_fallback_enabled: bool = False
    rollout_database: Path | None = None
    ai_daily_limit: int = 10
    ai_minute_limit: int = 2
    ai_global_daily_limit: int = 100
    cors_origins: list[str] = ['http://localhost:8080', 'http://127.0.0.1:8080']


@lru_cache
def get_settings():
    return Settings()
