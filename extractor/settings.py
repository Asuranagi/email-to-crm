from functools import cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).parent.parent / ".env"


class ConfigurationError(RuntimeError):
    """Сервису не хватает настроек: ключей, модели или файла промпта."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    openrouter_api_key: SecretStr | None = None
    openrouter_model: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_s: float = 60.0
    service_api_key: SecretStr | None = None

    def missing_llm_settings(self) -> list[str]:
        required = {"OPENROUTER_API_KEY": self.openrouter_api_key, "OPENROUTER_MODEL": self.openrouter_model}
        return [name for name, value in required.items() if not value]


@cache
def get_settings() -> Settings:
    return Settings()
