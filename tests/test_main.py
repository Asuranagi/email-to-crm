import pytest
from fastapi.testclient import TestClient

from demo_crm.app import demo_app
from demo_crm.settings import DemoSettings, get_demo_settings
from main import app


@pytest.fixture
def client():
    yield TestClient(app)
    demo_app.dependency_overrides.clear()


def test_page_is_served_from_root(client):
    page = client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "Проверить почту" in page.text
    for asset in ("/demo/static/app.js", "/demo/static/app.css"):
        assert client.get(asset).status_code == 200, asset


def test_page_files_are_public_but_demo_data_needs_password(client):
    demo_app.dependency_overrides[get_demo_settings] = lambda: DemoSettings(_env_file=None, password="secret")
    assert client.get("/demo/static/app.js").status_code == 200
    assert client.get("/demo/cards").status_code == 401


def test_api_routes_are_not_shadowed(client):
    assert client.get("/health").status_code == 200
    assert client.get("/v1/emails/extract").status_code == 405
    missing = client.get("/nope")
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "http_404")
