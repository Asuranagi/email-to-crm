"""Модели запросов и ответов HTTP API."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from extractor.schemas import CrmCard

MAX_RAW_CHARS = 10_000_000
MAX_BODY_CHARS = 500_000


class ExtractRequest(BaseModel):
    """Письмо: либо исходный .eml в поле raw, либо разобранные поля from, to, subject, body."""

    model_config = ConfigDict(populate_by_name=True)

    raw: str | None = Field(
        None,
        max_length=MAX_RAW_CHARS,
        description="Исходное письмо в формате .eml целиком: заголовки и тело. Если передано, остальные поля письма не нужны.",
    )
    from_: str | None = Field(
        None,
        alias="from",
        description="Отправитель: «Имя <email>» или просто email. Обязательно, если нет raw.",
    )
    reply_to: str | None = Field(
        None,
        description=(
            "Адрес для ответа (заголовок Reply-To). Заявки с сайта и из тикет-систем приходят с noreply, "
            "а настоящий адрес клиента — здесь. Если отличается от from, клиент в базе ищется сначала по нему."
        ),
    )
    to: str | None = Field(None, description="Получатель.")
    subject: str | None = Field(None, description="Тема письма.")
    body: str | None = Field(None, max_length=MAX_BODY_CHARS, description="Текст письма.")
    body_html: str | None = Field(
        None,
        max_length=MAX_BODY_CHARS,
        description="HTML-версия письма. Используется, только если body пустой: сервис сам превратит HTML в текст.",
    )
    received_at: datetime | None = Field(
        None,
        description=(
            "Когда письмо получено, ISO 8601. От этой даты считаются сроки вроде «до пятницы». "
            "Если не передано — берётся заголовок Date из raw, а если и его нет — время запроса по Москве."
        ),
    )

    @model_validator(mode="after")
    def _one_source(self) -> "ExtractRequest":
        fields = (self.from_, self.reply_to, self.to, self.subject, self.body, self.body_html)
        if self.raw is not None:
            if any(value is not None for value in fields):
                raise ValueError("Передайте либо raw, либо поля письма (from, to, subject, body), но не то и другое сразу")
            return self
        if not self.from_:
            raise ValueError("Нужно поле from или raw")
        if not (self.body or self.body_html):
            raise ValueError("Нужно поле body (или body_html) либо raw")
        return self


class ExtractMeta(BaseModel):
    model: str = Field(description="Модель OpenRouter, которая обработала письмо.")
    attempts: int = Field(description="Сколько раз вызывали модель: 2 — первый ответ не прошёл проверку схемы.")
    prompt_tokens: int = Field(description="Токены на входе модели, сумма по попыткам.")
    completion_tokens: int = Field(description="Токены в ответе модели, сумма по попыткам.")
    cost_usd: float | None = Field(description="Стоимость по данным OpenRouter, $. null — провайдер стоимость не вернул.")
    llm_ms: int = Field(description="Время ответа модели, мс.")
    total_ms: int = Field(description="Полное время обработки запроса сервисом, мс.")


class ExtractResponse(BaseModel):
    card: CrmCard = Field(description="Карточка CRM.")
    meta: ExtractMeta = Field(description="Служебные данные обработки.")


class RequestTypeItem(BaseModel):
    code: str = Field(description="Значение card.request_type.")
    name: str
    description: str


class UrgencyLevelItem(BaseModel):
    code: str = Field(description="Значение card.urgency.level.")
    name: str
    criteria: list[str]


class CatalogItem(BaseModel):
    sku: str = Field(description="Значение card.products[].sku.")
    name: str
    category: str
    synonyms: list[str]


class DictionariesResponse(BaseModel):
    request_types: list[RequestTypeItem] = Field(description="Типы обращений.")
    urgency_levels: list[UrgencyLevelItem] = Field(description="Уровни срочности.")
    products: list[CatalogItem] = Field(description="Каталог товаров и услуг.")
    field_paths: list[str] = Field(
        description="Пути полей карточки — возможные значения evidence[].field и needs_review[].field."
    )


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = Field(
        description="ok — сервис полностью настроен; degraded — работает, но извлечение недоступно (см. checks)."
    )
    checks: dict[str, bool] = Field(
        description="prompt — есть файл промпта; llm_settings — заданы OPENROUTER_API_KEY и OPENROUTER_MODEL; "
        "service_api_key — задан SERVICE_API_KEY."
    )


class ErrorBody(BaseModel):
    code: str = Field(description="Машинный код ошибки, см. таблицу в описании API.")
    message: str = Field(description="Понятное описание для человека.")
    details: Any | None = Field(None, description="Подробности, если есть: например, какие поля запроса неверны.")


class ErrorResponse(BaseModel):
    error: ErrorBody
