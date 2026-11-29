import pytest

from extractor import prompting
from extractor.api import app as api_app
from extractor.settings import Settings, get_settings
from tests.helpers import API_KEY


@pytest.fixture
def api_settings():
    return Settings(_env_file=None, service_api_key=API_KEY, openrouter_api_key="x", openrouter_model="fake/model")


@pytest.fixture
def configured_api(api_settings, monkeypatch, tmp_path):
    """Приложение API с настройками и промптом. Модель тест кладёт в app.state.llm сам."""
    prompt = tmp_path / "extract.md"
    prompt.write_text("ИНСТРУКЦИЯ", encoding="utf-8")
    monkeypatch.setattr(prompting, "INSTRUCTIONS_PATH", prompt)
    api_app.dependency_overrides[get_settings] = lambda: api_settings
    api_app.state.llm = None
    yield api_app
    api_app.dependency_overrides.clear()
