"""HTTP API сервиса «письмо → карточка CRM».

Запуск: uv run uvicorn extractor.api:app
"""

import json
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import openai
from fastapi import APIRouter, Body, Depends, FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from starlette.exceptions import HTTPException as StarletteHTTPException

from extractor import prompting, resources
from extractor.api_models import (
    DictionariesResponse,
    ErrorResponse,
    ExtractMeta,
    ExtractRequest,
    ExtractResponse,
    HealthResponse,
)
from extractor.llm import LlmClient
from extractor.parsing import ParsedEmail, from_fields, parse_eml
from extractor.pipeline import ExtractionError, Llm, extract_card
from extractor.settings import ConfigurationError, Settings, get_settings

logger = logging.getLogger(__name__)

DOCS_DIR = Path(__file__).parent / "docs"
EXAMPLES = json.loads((DOCS_DIR / "examples.json").read_text(encoding="utf-8"))
COMPANY_TZ = ZoneInfo("Europe/Moscow")
# Коды, на которых повторяет и сам клиент OpenAI; остальные ошибки повтором не лечатся.
RETRYABLE_PROVIDER_STATUSES = {408, 409, 429}


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def _error_response(status_code: int, code: str, message: str, details: Any = None) -> JSONResponse:
    body = ErrorResponse.model_validate({"error": {"code": code, "message": message, "details": details}})
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


def _error_doc(status_code: int, description: str) -> dict[str, Any]:
    return {
        "model": ErrorResponse,
        "description": description,
        "content": {"application/json": {"example": EXAMPLES["errors"][str(status_code)]}},
    }


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app.state.llm = None
    yield
    if isinstance(app.state.llm, LlmClient):
        await app.state.llm.close()


app = FastAPI(
    title="СтекПро: письмо → карточка CRM",
    version="0.1.0",
    description=(DOCS_DIR / "api.md").read_text(encoding="utf-8"),
    lifespan=lifespan,
    openapi_tags=[
        {"name": "Письма", "description": "Извлечение карточки CRM из письма."},
        {"name": "Справочники", "description": "Допустимые значения полей карточки."},
        {"name": "Служебное", "description": "Состояние сервиса."},
    ],
)


@app.exception_handler(ApiError)
async def _api_error(request: Request, error: ApiError) -> JSONResponse:
    return _error_response(error.status_code, error.code, error.message, error.details)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    details = [
        {"field": ".".join(str(part) for part in e["loc"][1:]) or "body", "message": e["msg"].removeprefix("Value error, ")}
        for e in error.errors()
    ]
    return _error_response(422, "invalid_request", "Тело запроса не прошло проверку", details)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
    return _error_response(error.status_code, f"http_{error.status_code}", str(error.detail))


@app.exception_handler(Exception)
async def _unexpected_error(request: Request, error: Exception) -> JSONResponse:
    # Трейсбек в лог пишет сам Starlette: после ответа он пробрасывает исключение серверу.
    return _error_response(500, "internal_error", "Внутренняя ошибка сервиса. Подробности — в логах сервиса.")


_api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Ключ доступа к API (переменная SERVICE_API_KEY на сервере).",
)


def require_api_key(
    key: Annotated[str | None, Security(_api_key_header)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    if not settings.service_api_key:
        raise ApiError(503, "not_configured", "Сервис не настроен: не задан SERVICE_API_KEY")
    expected = settings.service_api_key.get_secret_value().encode()
    if key is None or not secrets.compare_digest(key.encode(), expected):
        raise ApiError(401, "unauthorized", "Нет заголовка X-API-Key или ключ неверный")


def _resolve_llm(app: FastAPI, settings: Settings) -> Llm:
    problems = settings.missing_llm_settings()
    if problems:
        problems = [f"не заданы переменные окружения: {', '.join(problems)}"]
    if not prompting.instructions_exist():
        problems.append(f"нет файла промпта {prompting.INSTRUCTIONS_PATH.name}")
    if problems:
        raise ApiError(503, "not_configured", f"Сервис не настроен: {'; '.join(problems)}")
    if app.state.llm is None:
        app.state.llm = LlmClient(settings)
    return app.state.llm


v1 = APIRouter(
    prefix="/v1",
    dependencies=[Depends(require_api_key)],
    responses={
        401: _error_doc(401, "Нет заголовка X-API-Key или ключ неверный."),
        503: _error_doc(503, "Сервису не хватает настроек."),
    },
)


def _to_parsed_email(payload: ExtractRequest) -> ParsedEmail:
    if payload.raw is not None:
        email = parse_eml(payload.raw.encode("utf-8", errors="replace"))
    else:
        email = from_fields(
            sender=payload.from_ or "",
            reply_to=payload.reply_to or "",
            to=payload.to or "",
            subject=payload.subject or "",
            body=payload.body,
            html=payload.body_html,
        )
    received_at = payload.received_at or email.date or datetime.now(COMPANY_TZ)
    return replace(email, date=received_at)


def _provider_message(error: openai.APIStatusError) -> str:
    """Текст ошибки из ответа провайдера, без префикса «Error code: N», который добавляет клиент OpenAI."""
    message = error.body.get("message") if isinstance(error.body, dict) else None
    text = message if isinstance(message, str) and message else error.message
    return text.rstrip(". ")


@v1.post(
    "/emails/extract",
    tags=["Письма"],
    summary="Извлечь карточку CRM из письма",
    description=(
        "Принимает письмо — исходный `.eml` в поле `raw` или поля `from`, `reply_to`, `to`, `subject`, `body` — "
        "и возвращает карточку CRM и служебные данные: модель, токены, время, стоимость. "
        "Обработка занимает несколько секунд: внутри вызывается языковая модель."
    ),
    response_description="Карточка CRM и служебные данные обработки.",
    responses={
        200: {"content": {"application/json": {"example": EXAMPLES["response"]}}},
        422: _error_doc(422, "Тело запроса не прошло проверку или в письме нет текста."),
        502: _error_doc(502, "Модель вернула ответ не по схеме, провайдер модели недоступен или отклонил запрос."),
        504: _error_doc(504, "Модель не ответила вовремя."),
    },
)
async def extract(
    payload: Annotated[
        ExtractRequest,
        Body(
            openapi_examples={
                "fields": {
                    "summary": "Поля письма",
                    "description": "CRM уже разобрала письмо и передаёт отправителя, тему и текст.",
                    "value": EXAMPLES["request_fields"],
                },
                "raw": {
                    "summary": "Исходный .eml",
                    "description": "CRM передаёт письмо целиком, сервис сам разбирает заголовки, кодировки и HTML.",
                    "value": EXAMPLES["request_raw"],
                },
            }
        ),
    ],
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ExtractResponse:
    started = time.perf_counter()
    email = _to_parsed_email(payload)
    if not email.text:
        raise ApiError(422, "empty_email", "В письме не нашлось текста")
    llm = _resolve_llm(request.app, settings)

    try:
        result = await extract_card(email, llm)
    except ExtractionError as error:
        raise ApiError(
            502,
            "llm_invalid_response",
            "Модель дважды вернула ответ не по схеме карточки. Запрос можно повторить.",
            {"attempts": error.usage.attempts, "cost_usd": error.usage.cost_usd},
        ) from error
    except openai.APITimeoutError as error:
        raise ApiError(504, "llm_timeout", "Модель не ответила вовремя. Запрос можно повторить.") from error
    except openai.APIStatusError as error:
        logger.warning("Провайдер модели вернул %s: %s", error.status_code, error.message)
        if error.status_code in RETRYABLE_PROVIDER_STATUSES or error.status_code >= 500:
            raise ApiError(
                502, "llm_error", f"Провайдер модели вернул ошибку {error.status_code}. Запрос можно повторить."
            ) from error
        raise ApiError(
            502,
            "llm_rejected",
            f"Провайдер модели отклонил запрос (код {error.status_code}): {_provider_message(error)}. "
            "Повтор не поможет, проверьте настройки сервиса.",
        ) from error
    except openai.APIConnectionError as error:
        raise ApiError(502, "llm_error", "Провайдер модели недоступен. Запрос можно повторить.") from error
    except ConfigurationError as error:
        raise ApiError(503, "not_configured", f"Сервис не настроен: {error}") from error

    usage = result.usage
    meta = ExtractMeta(
        model=usage.model,
        attempts=usage.attempts,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=usage.cost_usd,
        llm_ms=round(usage.latency_s * 1000),
        total_ms=round((time.perf_counter() - started) * 1000),
    )
    logger.info(
        "Письмо обработано: %s, %d мс, %s",
        result.card.request_type,
        meta.total_ms,
        f"${meta.cost_usd:.5f}" if meta.cost_usd is not None else "стоимость неизвестна",
    )
    return ExtractResponse(card=result.card, meta=meta)


@v1.get(
    "/dictionaries",
    tags=["Справочники"],
    summary="Справочники значений карточки",
    description=(
        "Типы обращений, уровни срочности, каталог товаров и пути полей карточки. "
        "По ним CRM сопоставляет коды из карточки со своими списками."
    ),
)
def dictionaries() -> DictionariesResponse:
    return DictionariesResponse.model_validate(
        {
            "request_types": resources.request_types(),
            "urgency_levels": resources.urgency_spec()["levels"],
            "products": resources.products(),
            "field_paths": resources.field_paths(include_code=True),
        }
    )


app.include_router(v1)


@app.get(
    "/health",
    tags=["Служебное"],
    summary="Состояние сервиса",
    description="Без ключа доступа. Показывает, настроен ли сервис для извлечения карточек.",
)
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    checks = {
        "prompt": prompting.instructions_exist(),
        "llm_settings": not settings.missing_llm_settings(),
        "service_api_key": bool(settings.service_api_key),
    }
    return HealthResponse(status="ok" if all(checks.values()) else "degraded", checks=checks)
