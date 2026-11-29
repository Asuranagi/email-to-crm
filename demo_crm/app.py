"""Бэкенд демо-CRM. Монтируется в основное приложение на /demo (см. main.py)."""

import asyncio
import base64
import binascii
import logging
import secrets
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from demo_crm import mail
from demo_crm.api_client import ApiCallError, ExtractorApi
from demo_crm.mail import ImapInbox, Inbox, InboxMessage, MailboxError
from demo_crm.settings import DemoSettings, get_demo_settings
from demo_crm.store import CardStore

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
SYNC_LIMIT = 20
PARALLEL_REQUESTS = 3
_SYNC_LOCK = asyncio.Lock()


class DemoError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str, details: Any = None, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def _error_response(status_code: int, code: str, message: str, details: Any = None,
                    headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details}},
        headers=headers,
    )


def require_password(
    request: Request, settings: Annotated[DemoSettings, Depends(get_demo_settings)]
) -> None:
    if not settings.password:
        return
    scheme, _, encoded = request.headers.get("Authorization", "").partition(" ")
    try:
        password = base64.b64decode(encoded, validate=True).decode().partition(":")[2]
    except (binascii.Error, UnicodeDecodeError):
        password = ""
    expected = settings.password.get_secret_value()
    if scheme.lower() != "basic" or not secrets.compare_digest(password.encode(), expected.encode()):
        raise DemoError(
            401, "unauthorized", "Нужен пароль демо (логин любой)",
            headers={"WWW-Authenticate": 'Basic realm="demo", charset="UTF-8"'},
        )


demo_app = FastAPI(
    title="Демо-CRM",
    version="0.1.0",
    description=(
        "Имитация CRM, которая пользуется сервисом «письмо → карточка CRM». Не часть продукта: "
        "забирает письма из тестового ящика и отправляет их в API по HTTP с ключом X-API-Key. "
        "Если задан DEMO_PASSWORD, все запросы — с паролем (HTTP Basic, логин любой)."
    ),
    dependencies=[Depends(require_password)],
)
# Файлы страницы открыты и без пароля: данных в них нет, а пароль спросят на первом запросе к /demo.
demo_app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@demo_app.exception_handler(DemoError)
async def _demo_error(request: Request, error: DemoError) -> JSONResponse:
    return _error_response(error.status_code, error.code, error.message, error.details, error.headers)


@demo_app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    details = [
        {"field": ".".join(str(part) for part in e["loc"][1:]) or "body", "message": e["msg"].removeprefix("Value error, ")}
        for e in error.errors()
    ]
    return _error_response(422, "invalid_request", "Тело запроса не прошло проверку", details)


@demo_app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
    return _error_response(error.status_code, f"http_{error.status_code}", str(error.detail))


def get_store(settings: Annotated[DemoSettings, Depends(get_demo_settings)]) -> CardStore:
    return CardStore(settings.store_path)


def get_inbox(settings: Annotated[DemoSettings, Depends(get_demo_settings)]) -> Inbox:
    if not settings.imap_user or not settings.imap_password:
        raise DemoError(503, "not_configured", "Почта не настроена: нужны DEMO_IMAP_USER и DEMO_IMAP_PASSWORD")
    return ImapInbox(settings.imap_host, settings.imap_user, settings.imap_password.get_secret_value())


async def get_api(settings: Annotated[DemoSettings, Depends(get_demo_settings)]) -> AsyncIterator[ExtractorApi]:
    if not settings.api_key:
        raise DemoError(503, "not_configured", "Демо не настроено: нужен DEMO_API_KEY")
    async with ExtractorApi(
        settings.api_url, settings.api_key.get_secret_value(), timeout=settings.api_timeout_s
    ) as api:
        yield api


def _record(source: str, email: dict[str, Any], raw: str | None, *,
            result: dict[str, Any] | None = None, error: ApiCallError | None = None) -> dict[str, Any]:
    return {
        "source": source,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": "error" if error else "ok",
        "email": email,
        "raw": raw,
        "card": result["card"] if result else None,
        "meta": result["meta"] if result else None,
        "error": {"code": error.code, "message": error.message} if error else None,
    }


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    card = record["card"] or {}
    contact = card.get("contact") or {}
    return {
        "id": record["id"],
        "source": record["source"],
        "created_at": record["created_at"],
        "status": record["status"],
        "from": record["email"]["from"],
        "subject": record["email"]["subject"],
        "received_at": record["email"]["date"],
        "request_type": card.get("request_type"),
        "company": (card.get("company") or {}).get("name"),
        "contact": contact.get("full_name"),
        "contact_email": contact.get("email"),
        "summary": card.get("summary"),
        "products": card.get("products") or [],
        "urgency": (card.get("urgency") or {}).get("level"),
        "crm_client_id": card.get("crm_client_id"),
        "needs_review": len(card.get("needs_review") or []),
        "error": record["error"],
    }


@demo_app.post("/inbox/sync", summary="Забрать новые письма из ящика и отправить в API")
async def sync_inbox(
    store: Annotated[CardStore, Depends(get_store)],
    inbox: Annotated[Inbox, Depends(get_inbox)],
    api: Annotated[ExtractorApi, Depends(get_api)],
) -> dict[str, Any]:
    """Непрочитанные письма из «Входящих» уходят в API, карточки сохраняются.

    Прочитанным письмо помечается, только когда по нему есть запись. Если API временно
    недоступно, письмо остаётся непрочитанным и уйдёт при следующей синхронизации.
    Синхронизации идут по одной: вторая ждёт первую, иначе обе возьмут одни и те же письма.
    """
    async with _SYNC_LOCK:
        return await _sync(store, inbox, api)


async def _sync(store: CardStore, inbox: Inbox, api: ExtractorApi) -> dict[str, Any]:
    try:
        messages = await asyncio.to_thread(inbox.fetch_unseen, SYNC_LIMIT)
    except MailboxError as error:
        raise DemoError(502, "mailbox_error", str(error)) from error

    semaphore = asyncio.Semaphore(PARALLEL_REQUESTS)

    async def handle(message: InboxMessage) -> dict[str, Any]:
        email = mail.describe(message.raw)
        if email["message_id"] and store.has_message_id(email["message_id"]):
            return {"outcome": "duplicate"}
        raw = mail.as_text(message.raw)
        async with semaphore:
            try:
                result = await api.extract({"raw": raw})
            except ApiCallError as error:
                if not error.permanent:
                    return {"outcome": "failed", "subject": email["subject"],
                            "error": {"code": error.code, "message": error.message}}
                return {"outcome": "saved", "record": store.add(_record("imap", email, raw, error=error))}
        return {"outcome": "saved", "record": store.add(_record("imap", email, raw, result=result))}

    outcomes = await asyncio.gather(*(handle(m) for m in messages))
    done = [m.uid for m, o in zip(messages, outcomes, strict=True) if o["outcome"] != "failed"]
    try:
        await asyncio.to_thread(inbox.mark_seen, done)
    except MailboxError as error:
        logger.warning("Не удалось пометить письма прочитанными: %s", error)

    saved = [_summary(o["record"]) for o in outcomes if o["outcome"] == "saved"]
    failed = [{k: o[k] for k in ("subject", "error")} for o in outcomes if o["outcome"] == "failed"]
    logger.info("Синхронизация: писем %d, записей %d, ошибок %d", len(messages), len(saved), len(failed))
    return {
        "fetched": len(messages),
        "saved": saved,
        "duplicates": sum(o["outcome"] == "duplicate" for o in outcomes),
        "failed": failed,
    }


class ManualEmail(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    raw: str | None = Field(None, description="Исходное письмо целиком (.eml)")
    from_: str | None = Field(None, alias="from", description="Отправитель: «Имя <адрес>» или адрес")
    reply_to: str | None = Field(None, description="Адрес для ответа (Reply-To), если письмо пришло с noreply")
    to: str | None = None
    subject: str | None = None
    body: str | None = Field(None, description="Текст письма")


@demo_app.post("/emails/manual", summary="Обработать письмо, вставленное вручную")
async def process_manual(
    payload: ManualEmail,
    store: Annotated[CardStore, Depends(get_store)],
    api: Annotated[ExtractorApi, Depends(get_api)],
) -> dict[str, Any]:
    """Письмо отправляется в API как есть. Код и текст ошибки API возвращаются без изменений;
    статус 422, если API отклонило письмо, иначе 502 или 504."""
    try:
        result = await api.extract(payload.model_dump(by_alias=True, exclude_none=True))
    except ApiCallError as error:
        status = 422 if error.permanent else 504 if error.code in ("api_timeout", "llm_timeout") else 502
        raise DemoError(status, error.code, error.message, error.details) from error

    if payload.raw is not None:
        email = mail.describe(payload.raw.encode("utf-8", errors="replace"))
    else:
        email = {"message_id": None, "from": payload.from_ or "", "reply_to": payload.reply_to or "",
                 "to": payload.to or "", "subject": payload.subject or "", "date": None,
                 "text": payload.body or "", "text_is_html": False}
    return store.add(_record("manual", email, payload.raw, result=result))


@demo_app.get("/dictionaries", summary="Справочники сервиса: названия типов обращений, срочности и товаров")
async def dictionaries(api: Annotated[ExtractorApi, Depends(get_api)]) -> dict[str, Any]:
    """CRM сопоставляет коды из карточки со своими названиями по GET /v1/dictionaries."""
    try:
        return await api.dictionaries()
    except ApiCallError as error:
        raise DemoError(502, error.code, error.message) from error


@demo_app.get("/cards", summary="Список карточек, новые сверху")
def list_cards(store: Annotated[CardStore, Depends(get_store)]) -> list[dict[str, Any]]:
    return [_summary(r) for r in reversed(store.all())]


@demo_app.get("/cards/{card_id}", summary="Карточка вместе с исходным письмом")
def get_card(card_id: int, store: Annotated[CardStore, Depends(get_store)]) -> dict[str, Any]:
    record = store.get(card_id)
    if record is None:
        raise DemoError(404, "not_found", f"Карточки {card_id} нет")
    return record
