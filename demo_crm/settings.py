from functools import cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).parent.parent
ENV_FILE = ROOT / ".env"


class DemoSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", env_prefix="DEMO_", env_ignore_empty=True, extra="ignore"
    )

    api_url: str = "http://127.0.0.1:8000"
    api_key: SecretStr | None = None
    api_timeout_s: float = 180.0
    password: SecretStr | None = None
    imap_host: str = "imap.yandex.ru"
    imap_user: str | None = None
    imap_password: SecretStr | None = None
    store_path: Path = ROOT / "demo_data" / "cards.json"


@cache
def get_demo_settings() -> DemoSettings:
    return DemoSettings()
