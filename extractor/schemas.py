"""Схемы карточки по dictionaries/fields.yaml.

LlmExtraction — ответ модели, CrmCard — итоговая карточка после проверок кода.
Допустимые значения enum-полей берутся из справочников, а состав полей
сверяется с fields.yaml в tests/test_dictionaries.py.
"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict

from extractor import resources

RequestTypeCode = Literal[resources.request_type_codes()]  # type: ignore[valid-type]
UrgencyCode = Literal[resources.urgency_codes()]  # type: ignore[valid-type]
Sku = Literal[resources.product_skus()]  # type: ignore[valid-type]
ModelFieldPath = Literal[resources.field_paths(include_code=False)]  # type: ignore[valid-type]
FieldPath = Literal[resources.field_paths(include_code=True)]  # type: ignore[valid-type]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Company(_Strict):
    name: str
    inn: str | None


class Contact(_Strict):
    full_name: str | None
    position: str | None
    email: str
    phone: str | None


class Product(_Strict):
    sku: Sku | None
    raw_name: str
    quantity: int | None


class Urgency(_Strict):
    level: UrgencyCode
    reason: str


class Deadline(_Strict):
    date: dt.date | None
    raw: str


class Evidence(_Strict):
    field: ModelFieldPath
    quote: str


class ModelReviewFlag(_Strict):
    field: ModelFieldPath
    reason: str


class ReviewFlag(_Strict):
    field: FieldPath
    reason: str


class _CardFields(_Strict):
    request_type: RequestTypeCode
    company: Company | None
    contact: Contact
    summary: str
    products: list[Product]
    urgency: Urgency
    deadline: Deadline | None
    evidence: list[Evidence]


class LlmExtraction(_CardFields):
    """Ответ модели: все поля карточки, кроме тех, что заполняет код."""

    needs_review: list[ModelReviewFlag]


class CrmCard(_CardFields):
    """Итоговая карточка: ответ модели, crm_client_id и флаги проверок кода."""

    crm_client_id: str | None
    needs_review: list[ReviewFlag]
