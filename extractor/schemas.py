"""Схемы карточки по dictionaries/fields.yaml.

LlmExtraction — ответ модели, CrmCard — итоговая карточка после проверок кода.
Допустимые значения enum-полей и описания полей берутся из справочников, а состав
полей сверяется с fields.yaml в tests/test_dictionaries.py.
"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from extractor import resources

RequestTypeCode = Literal[resources.request_type_codes()]  # type: ignore[valid-type]
UrgencyCode = Literal[resources.urgency_codes()]  # type: ignore[valid-type]
Sku = Literal[resources.product_skus()]  # type: ignore[valid-type]
ModelFieldPath = Literal[resources.field_paths(include_code=False)]  # type: ignore[valid-type]
FieldPath = Literal[resources.field_paths(include_code=True)]  # type: ignore[valid-type]


def _doc(path: str) -> str:
    return resources.field_docs()[path]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Company(_Strict):
    name: str = Field(description=_doc("company.name"))
    inn: str | None = Field(description=_doc("company.inn"))


class Contact(_Strict):
    full_name: str | None = Field(description=_doc("contact.full_name"))
    position: str | None = Field(description=_doc("contact.position"))
    email: str = Field(description=_doc("contact.email"))
    phone: str | None = Field(description=_doc("contact.phone"))


class Product(_Strict):
    sku: Sku | None = Field(description=_doc("products.sku"))
    raw_name: str = Field(description=_doc("products.raw_name"))
    quantity: int | None = Field(description=_doc("products.quantity"))


class Urgency(_Strict):
    level: UrgencyCode = Field(description=_doc("urgency.level"))
    reason: str = Field(description=_doc("urgency.reason"))


class Deadline(_Strict):
    date: dt.date | None = Field(description=_doc("deadline.date"))
    raw: str = Field(description=_doc("deadline.raw"))


class Evidence(_Strict):
    field: ModelFieldPath = Field(description=_doc("evidence.field"))
    quote: str = Field(description=_doc("evidence.quote"))


class ModelReviewFlag(_Strict):
    field: ModelFieldPath = Field(description=_doc("needs_review.field"))
    reason: str = Field(description=_doc("needs_review.reason"))


class ReviewFlag(_Strict):
    field: FieldPath = Field(description=_doc("needs_review.field"))
    reason: str = Field(description=_doc("needs_review.reason"))


class _CardFields(_Strict):
    request_type: RequestTypeCode = Field(description=_doc("request_type"))
    company: Company | None = Field(description=_doc("company"))
    contact: Contact = Field(description=_doc("contact"))
    summary: str = Field(description=_doc("summary"))
    products: list[Product] = Field(description=_doc("products"))
    urgency: Urgency = Field(description=_doc("urgency"))
    deadline: Deadline | None = Field(description=_doc("deadline"))
    evidence: list[Evidence] = Field(description=_doc("evidence"))


class LlmExtraction(_CardFields):
    """Ответ модели: все поля карточки, кроме тех, что заполняет код."""

    needs_review: list[ModelReviewFlag] = Field(description=_doc("needs_review"))


class CrmCard(_CardFields):
    """Карточка CRM, извлечённая из письма: ответ модели после проверок кода."""

    crm_client_id: str | None = Field(description=_doc("crm_client_id"))
    needs_review: list[ReviewFlag] = Field(description=_doc("needs_review"))
