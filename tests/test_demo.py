import ast
import asyncio
import io
import json
from email.generator import BytesGenerator
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from demo_crm import mail
from demo_crm.api_client import ExtractorApi
from demo_crm.app import demo_app, get_api, get_inbox, sync_inbox
from demo_crm.mail import InboxMessage
from demo_crm.send_test_emails import prepare
from demo_crm.settings import DemoSettings, get_demo_settings
from demo_crm.store import CardStore
from extractor.llm import LlmReply
from tests.helpers import API_KEY, EMAILS, SITE_FORM, golden, model_reply

DEMO_DIR = Path(__file__).parent.parent / "demo_crm"
EMPTY_EMAIL = b"From: a@b.example\r\nSubject: pusto\r\nMessage-ID: <empty@b.example>\r\n\r\n   \r\n"


class FakeInbox:
    def __init__(self, *raws: bytes) -> None:
        self.messages = [InboxMessage(str(i), raw) for i, raw in enumerate(raws, 1)]
        self.seen: list[str] = []

    def fetch_unseen(self, limit: int) -> list[InboxMessage]:
        return [m for m in self.messages if m.uid not in self.seen][:limit]

    def mark_seen(self, uids: list[str]) -> None:
        self.seen.extend(uids)


class LlmByEmail:
    """Отвечает эталоном того письма, тема которого есть в запросе: письма идут в API параллельно."""

    model = "fake/model"

    def __init__(self, *emails: Path) -> None:
        self.replies = {mail.describe(p.read_bytes())["subject"]: model_reply(golden(p)) for p in emails}

    async def complete(self, messages, *, schema):
        reply = next((r for s, r in self.replies.items() if f"Тема: {s}" in messages[1]["content"]), "мусор")
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return LlmReply(content, prompt_tokens=1000, completion_tokens=200, cost_usd=0.001, latency_s=0.5)


@pytest.fixture
def demo_settings(tmp_path):
    return DemoSettings(
        _env_file=None, api_key=API_KEY, imap_user="inbox@yandex.example", imap_password="x",
        store_path=tmp_path / "cards.json",
    )


def api_over_asgi(app, key=API_KEY):
    async def dependency():
        async with ExtractorApi("http://api", key, transport=httpx2.ASGITransport(app=app)) as api:
            yield api
    return dependency


@pytest.fixture
def demo(configured_api, demo_settings):
    """Демо-CRM, которая ходит в настоящее приложение API по HTTP, но без сети."""
    demo_app.dependency_overrides[get_demo_settings] = lambda: demo_settings
    demo_app.dependency_overrides[get_api] = api_over_asgi(configured_api)
    with TestClient(demo_app) as client:
        yield client
    demo_app.dependency_overrides.clear()


def use_inbox(*raws: bytes) -> FakeInbox:
    inbox = FakeInbox(*raws)
    demo_app.dependency_overrides[get_inbox] = lambda: inbox
    return inbox


def test_demo_does_not_import_product():
    for path in DEMO_DIR.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert not any(n.split(".")[0] == "extractor" for n in names), f"{path.name} импортирует {names}"


def test_sync_saves_cards_and_marks_emails_seen(demo, configured_api):
    configured_api.state.llm = LlmByEmail(EMAILS[1], EMAILS[4])
    inbox = use_inbox(EMAILS[1].read_bytes(), EMAILS[4].read_bytes())

    body = demo.post("/inbox/sync").json()
    assert (body["fetched"], len(body["saved"]), body["duplicates"], body["failed"]) == (2, 2, 0, [])
    assert sorted(inbox.seen) == ["1", "2"]

    cards = demo.get("/cards").json()
    assert {c["subject"]: (c["request_type"], c["crm_client_id"]) for c in cards} == {
        "касперский": ("quote", "CL-008"),
        "Автоматический ответ: Счёт № 1847 от 26.11.2026": ("not_lead", "CL-001"),
    }
    assert [c["id"] for c in cards] == sorted((c["id"] for c in cards), reverse=True)

    record = demo.get(f"/cards/{next(c['id'] for c in cards if c['subject'] == 'касперский')}").json()
    assert record["card"] == golden(EMAILS[1])
    assert record["meta"]["model"] == "fake/model"
    assert record["email"]["from"] == "Сергей Котов <s.kotov@hlebdom.example>"
    assert "касперский кончается 10 декабря" in record["email"]["text"]
    assert record["raw"].startswith("From: Сергей Котов")


def test_resync_of_same_message_is_duplicate(demo, configured_api):
    configured_api.state.llm = LlmByEmail(EMAILS[1])
    inbox = use_inbox(EMAILS[1].read_bytes())
    demo.post("/inbox/sync")
    inbox.seen.clear()

    body = demo.post("/inbox/sync").json()
    assert (body["fetched"], body["saved"], body["duplicates"]) == (1, [], 1)
    assert inbox.seen == ["1"] and len(demo.get("/cards").json()) == 1


class SlowApi:
    """Отвечает не сразу, как настоящее API: пока ждём модель, успевает начаться вторая синхронизация."""

    async def extract(self, payload):
        await asyncio.sleep(0.05)
        return {"card": golden(EMAILS[1]), "meta": {}}


def test_parallel_syncs_do_not_duplicate_cards(tmp_path):
    store = CardStore(tmp_path / "cards.json")
    inbox = FakeInbox(EMAILS[1].read_bytes())

    async def two_syncs():
        await asyncio.gather(sync_inbox(store, inbox, SlowApi()), sync_inbox(store, inbox, SlowApi()))

    asyncio.run(two_syncs())
    assert len(store.all()) == 1 and inbox.seen == ["1"]


def test_temporary_api_failure_leaves_email_unread(demo, configured_api):
    configured_api.state.llm = LlmByEmail()
    inbox = use_inbox(EMAILS[0].read_bytes())

    body = demo.post("/inbox/sync").json()
    assert body["failed"] == [{
        "subject": "Запрос КП: ноутбуки и мониторы для нового офиса",
        "error": {"code": "llm_invalid_response",
                  "message": "Модель дважды вернула ответ не по схеме карточки. Запрос можно повторить."},
    }]
    assert inbox.seen == [] and demo.get("/cards").json() == []


def test_wrong_api_key_leaves_email_unread(demo, configured_api):
    demo_app.dependency_overrides[get_api] = api_over_asgi(configured_api, key="wrong")
    inbox = use_inbox(EMAILS[0].read_bytes())
    body = demo.post("/inbox/sync").json()
    assert body["failed"][0]["error"]["code"] == "unauthorized"
    assert inbox.seen == []


def test_rejected_email_is_saved_with_error(demo, configured_api):
    inbox = use_inbox(EMPTY_EMAIL)
    body = demo.post("/inbox/sync").json()
    assert body["saved"][0]["status"] == "error"
    assert body["saved"][0]["error"] == {"code": "empty_email", "message": "В письме не нашлось текста"}
    assert inbox.seen == ["1"]


def test_manual_email(demo, configured_api):
    configured_api.state.llm = LlmByEmail(EMAILS[0])
    email = mail.describe(EMAILS[0].read_bytes())
    payload = {"from": email["from"], "to": email["to"], "subject": email["subject"], "body": email["text"]}

    response = demo.post("/emails/manual", json=payload)
    assert response.status_code == 200
    record = response.json()
    assert record["source"] == "manual" and record["raw"] is None
    assert record["card"] == golden(EMAILS[0])
    assert demo.get(f"/cards/{record['id']}").json() == record


def test_manual_email_passes_api_validation_error(demo):
    response = demo.post("/emails/manual", json={"subject": "Тема", "body": "Текст"})
    assert response.status_code == 422
    assert response.json() == {"error": {
        "code": "invalid_request",
        "message": "Тело запроса не прошло проверку",
        "details": [{"field": "body", "message": "Нужно поле from или raw"}],
    }}


def test_dictionaries_come_from_api(demo):
    body = demo.get("/dictionaries").json()
    assert {t["code"] for t in body["request_types"]} >= {"order", "not_lead"}
    assert any(p["sku"] == "NB-APL-MBA13" for p in body["products"])


def test_dictionaries_without_api_key(demo, demo_settings):
    del demo_app.dependency_overrides[get_api]
    demo_settings.api_key = None
    response = demo.get("/dictionaries")
    assert (response.status_code, response.json()["error"]["code"]) == (503, "not_configured")


def test_unknown_card_is_404(demo):
    response = demo.get("/cards/999")
    assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")


def test_password(demo, demo_settings):
    demo_settings.password = SecretStr("secret")
    response = demo.get("/cards")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"].startswith("Basic")
    assert demo.get("/cards", auth=("кто-угодно", "wrong")).status_code == 401
    assert demo.get("/cards", auth=("кто-угодно", "secret")).status_code == 200


def test_sync_without_mailbox_settings(demo, demo_settings):
    demo_settings.imap_password = None
    response = demo.post("/inbox/sync")
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "Почта не настроена: нужны DEMO_IMAP_USER и DEMO_IMAP_PASSWORD"


def test_non_utf8_email_survives_as_text():
    raw = ("From: a@b.example\nSubject: test\nMIME-Version: 1.0\n"
           "Content-Type: text/plain; charset=windows-1251\nContent-Transfer-Encoding: 8bit\n\n"
           "Нужен счёт\n").encode("cp1251")
    text = mail.as_text(raw)
    assert text.isascii()
    assert mail.describe(text.encode())["text"] == "Нужен счёт\n"


def test_store_keeps_records_between_instances(tmp_path):
    path = tmp_path / "sub" / "cards.json"
    first = CardStore(path).add({"email": {"message_id": "<a@x>"}})
    second = CardStore(path).add({"email": {"message_id": None}})
    store = CardStore(path)
    assert (first["id"], second["id"]) == (1, 2)
    assert store.get(2) == second and store.has_message_id("<a@x>")


def test_prepare_for_smtp_keeps_client_in_reply_to():
    original = EMAILS[4].read_bytes()
    message = prepare(original, sender="sender@yandex.example", recipient="inbox@yandex.example")
    out = io.BytesIO()
    BytesGenerator(out).flatten(message, linesep="\r\n")
    head = out.getvalue().split(b"\r\n\r\n")[0]

    assert head.isascii()
    sent = mail.describe(out.getvalue())
    source = mail.describe(original)
    assert sent["from"] == "Анна Ветрова <sender@yandex.example>"
    assert str(message["Reply-To"]) == source["from"]
    assert sent["to"] == "inbox@yandex.example"
    assert sent["message_id"] != source["message_id"]
    assert (sent["subject"], sent["date"], sent["text"]) == (source["subject"], source["date"], source["text"])
    assert message["Auto-Submitted"] == "auto-replied"


def test_prepare_keeps_existing_reply_to():
    message = prepare(SITE_FORM.read_bytes(), sender="sender@yandex.example", recipient="inbox@yandex.example")
    assert str(message["From"]) == "Сайт СтекПро <sender@yandex.example>"
    assert str(message["Reply-To"]) == "Марина Осипова <m.osipova@pixel-studio.example>"


def _smtp_copy(path: Path) -> bytes:
    """Письмо в том виде, в каком его доставит SMTP-скрипт: From — второй ящик на публичном домене."""
    out = io.BytesIO()
    BytesGenerator(out).flatten(prepare(path.read_bytes(), sender="sender@yandex.ru", recipient="inbox@yandex.ru"))
    return out.getvalue()


# Скрипт переносит адрес клиента в Reply-To, а при Reply-To домен важнее ИНН:
# при конфликте ИНН и домена в живом демо побеждает домен.
DEMO_CLIENT_DIFFERS = {
    "13_conflict_inn_domain": ("CL-005", "домен почты указывает на CL-005, а ИНН — на CL-001"),
}


def test_emails_sent_by_script_give_golden_cards(demo, configured_api):
    configured_api.state.llm = LlmByEmail(*EMAILS)
    use_inbox(*(_smtp_copy(p) for p in EMAILS))

    saved, failed = [], []
    while True:
        body = demo.post("/inbox/sync").json()
        saved, failed = saved + body["saved"], failed + body["failed"]
        if not body["saved"]:
            break
    assert (len(saved), failed) == (len(EMAILS), [])
    cards = {r["email"]["subject"]: r["card"] for r in (demo.get(f"/cards/{s['id']}").json() for s in saved)}
    for path in EMAILS:
        expected = golden(path)
        if path.stem in DEMO_CLIENT_DIFFERS:
            client_id, reason = DEMO_CLIENT_DIFFERS[path.stem]
            expected["crm_client_id"] = client_id
            expected["needs_review"] = [{"field": "crm_client_id", "reason": reason}]
        assert cards[mail.describe(path.read_bytes())["subject"]] == expected, path.stem
