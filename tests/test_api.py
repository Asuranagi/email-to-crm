import re

import httpx2
import openai
import pytest
from fastapi.testclient import TestClient

from extractor import prompting
from extractor.api import app
from extractor.parsing import parse_eml
from extractor.settings import Settings
from tests.helpers import API_KEY, EMAILS, SITE_FORM, FakeLlm, golden, model_reply

HEADERS = {"X-API-Key": API_KEY}


@pytest.fixture
def client(configured_api):
    with TestClient(configured_api, raise_server_exceptions=False) as test_client:
        yield test_client


def use_llm(*replies):
    llm = FakeLlm(*replies)
    app.state.llm = llm
    return llm


def fields_payload(email_path):
    email = parse_eml(email_path.read_bytes())
    payload = {"from": email.sender, "to": email.to, "subject": email.subject, "body": email.text,
               "received_at": email.date.isoformat()}
    return {**payload, "reply_to": email.reply_to} if email.reply_to else payload


def test_health_without_key(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"prompt": True, "llm_settings": True, "service_api_key": True},
    }


def test_health_degraded_without_prompt(client, monkeypatch, tmp_path):
    monkeypatch.setattr(prompting, "INSTRUCTIONS_PATH", tmp_path / "missing.md")
    body = client.get("/health").json()
    assert body["status"] == "degraded" and body["checks"]["prompt"] is False


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}])
def test_v1_requires_api_key(client, headers):
    response = client.get("/v1/dictionaries", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_dictionaries(client):
    body = client.get("/v1/dictionaries", headers=HEADERS).json()
    assert [t["code"] for t in body["request_types"]] == ["quote", "order", "support", "complaint", "other", "not_lead"]
    assert [u["code"] for u in body["urgency_levels"]] == ["high", "medium", "low"]
    assert len(body["products"]) == 25 and body["products"][0]["synonyms"]
    assert "crm_client_id" in body["field_paths"]


def test_extract_from_fields(client):
    email = EMAILS[0]
    llm = use_llm(model_reply(golden(email)))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(email))
    assert response.status_code == 200
    body = response.json()
    assert body["card"] == golden(email)
    assert body["meta"]["model"] == "fake/model"
    assert body["meta"]["prompt_tokens"] == 1000 and body["meta"]["cost_usd"] == 0.001
    assert body["meta"]["total_ms"] >= 0
    assert llm.calls[0][1]["content"].startswith("От: Ольга Дроздова")


def test_extract_from_fields_with_reply_to(client):
    llm = use_llm(model_reply(golden(SITE_FORM)))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(SITE_FORM))
    assert response.status_code == 200
    assert response.json()["card"] == golden(SITE_FORM)
    assert "Ответить: Марина Осипова <m.osipova@pixel-studio.example>" in llm.calls[0][1]["content"]


def test_email_without_date_is_received_now_in_moscow(client):
    llm = use_llm(model_reply(golden(EMAILS[0])))
    payload = fields_payload(EMAILS[0])
    del payload["received_at"]
    assert client.post("/v1/emails/extract", headers=HEADERS, json=payload).status_code == 200
    assert re.search(r"^Дата: \d{4}-\d{2}-\d{2} \d{2}:\d{2} \+0300$", llm.calls[0][1]["content"], re.MULTILINE)


def test_extract_from_raw_eml(client):
    email = EMAILS[3]
    use_llm(model_reply(golden(email)))
    raw = email.read_text(encoding="utf-8")
    response = client.post("/v1/emails/extract", headers=HEADERS, json={"raw": raw})
    assert response.status_code == 200
    assert response.json()["card"] == golden(email)


def test_html_body_is_converted(client):
    llm = use_llm(model_reply(golden(EMAILS[1])))
    payload = {"from": "Сергей Котов <s.kotov@hlebdom.example>", "subject": "касперский",
               "body_html": "<div>у нас касперский кончается 10 декабря, надо продлить на все компы.<br>"
                            "посчитайте сколько выйдет плз</div>"}
    assert client.post("/v1/emails/extract", headers=HEADERS, json=payload).status_code == 200
    assert "<div>" not in llm.calls[0][1]["content"]


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"subject": "Тема", "body": "Текст"}, "Нужно поле from или raw"),
        ({"from": "a@b.example"}, "Нужно поле body (или body_html) либо raw"),
        ({"raw": "From: a@b.example\n\nТекст", "from": "a@b.example"}, "Передайте либо raw, либо поля письма"),
    ],
)
def test_invalid_request(client, payload, message):
    response = client.post("/v1/emails/extract", headers=HEADERS, json=payload)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert error["details"][0]["message"].startswith(message)


def test_empty_email(client):
    use_llm()
    response = client.post("/v1/emails/extract", headers=HEADERS, json={"raw": "From: a@b.example\n\n   "})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "empty_email")


def test_model_garbage_twice_is_502(client):
    use_llm("не JSON", '{"request_type": "lead"}')
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(EMAILS[0]))
    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "llm_invalid_response"
    assert error["details"] == {"attempts": 2, "cost_usd": 0.002}


def test_model_timeout_is_504(client):
    use_llm(openai.APITimeoutError(request=httpx2.Request("POST", "https://openrouter.ai/api/v1")))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(EMAILS[0]))
    assert (response.status_code, response.json()["error"]["code"]) == (504, "llm_timeout")


def provider_error(status, message):
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://openrouter.ai/api/v1"))
    return openai.APIStatusError(
        f"Error code: {status} - {message}", response=response, body={"message": message, "code": status}
    )


def test_provider_rejection_is_not_retryable(client):
    use_llm(provider_error(402, "Insufficient credits."))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(EMAILS[0]))
    assert response.status_code == 502
    assert response.json()["error"] == {
        "code": "llm_rejected",
        "message": "Провайдер модели отклонил запрос (код 402): Insufficient credits. "
                   "Повтор не поможет, проверьте настройки сервиса.",
        "details": None,
    }


def test_provider_outage_is_retryable(client):
    use_llm(provider_error(503, "Service Unavailable"))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(EMAILS[0]))
    assert response.status_code == 502
    assert response.json()["error"] == {
        "code": "llm_error",
        "message": "Провайдер модели вернул ошибку 503. Запрос можно повторить.",
        "details": None,
    }


def test_unexpected_error_is_500_without_traceback(client):
    use_llm(RuntimeError("секретная деталь"))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(EMAILS[0]))
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "секретная" not in response.text and "Traceback" not in response.text


def test_invalid_request_is_reported_before_missing_config(client, api_settings):
    api_settings.openrouter_api_key = None
    response = client.post("/v1/emails/extract", headers=HEADERS, json={"subject": "Тема", "body": "Текст"})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_request")


def test_not_configured_is_503(client, api_settings):
    api_settings.openrouter_api_key = None
    use_llm(model_reply(golden(EMAILS[0])))
    response = client.post("/v1/emails/extract", headers=HEADERS, json=fields_payload(EMAILS[0]))
    assert response.status_code == 503
    error = response.json()["error"]
    assert error == {
        "code": "not_configured",
        "message": "Сервис не настроен: не заданы переменные окружения: OPENROUTER_API_KEY",
        "details": None,
    }


def test_missing_service_key_fails_closed(client, api_settings):
    api_settings.service_api_key = None
    response = client.get("/v1/dictionaries", headers=HEADERS)
    assert (response.status_code, response.json()["error"]["code"]) == (503, "not_configured")


def test_empty_env_values_count_as_missing(monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "")
    monkeypatch.setenv("OPENROUTER_MODEL", "")
    settings = Settings(_env_file=None)
    assert settings.service_api_key is None
    assert settings.missing_llm_settings() == ["OPENROUTER_API_KEY", "OPENROUTER_MODEL"]


def test_openapi_is_documented(client):
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/v1/emails/extract"]["post"]
    assert operation["summary"] == "Извлечь карточку CRM из письма"
    examples = operation["requestBody"]["content"]["application/json"]["examples"]
    assert set(examples) == {"fields", "raw"}
    assert {"200", "401", "422", "502", "503", "504"} <= set(operation["responses"])
    assert schema["components"]["securitySchemes"]["APIKeyHeader"]["name"] == "X-API-Key"
    assert schema["components"]["schemas"]["CrmCard"]["properties"]["summary"]["description"]
