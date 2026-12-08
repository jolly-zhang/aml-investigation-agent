from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(Exception):
    pass


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_timeout_sec: float = 20
    llm_temperature: float = 0
    agent_max_steps: int = 6
    database_url: str = ""
    fastapi_port: int = 8000
    debug_direct_api: bool = False


def load_settings(env_file: str | None = ".env") -> Settings:
    path = None
    if env_file:
        candidate = Path(env_file)
        if candidate.exists():
            path = candidate
    if path is None:
        settings = Settings(_env_file=None)
    else:
        settings = Settings(_env_file=path)
    missing = []
    if not settings.llm_api_key.strip():
        missing.append("LLM_API_KEY")
    if not settings.llm_base_url.strip():
        missing.append("LLM_BASE_URL")
    if not settings.llm_model.strip():
        missing.append("LLM_MODEL")
    if not settings.database_url.strip():
        missing.append("DATABASE_URL")
    if missing:
        raise ConfigError("缺少环境变量: " + ", ".join(missing))
    return settings
