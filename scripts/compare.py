"""Сверка карточки модели с эталоном из data/golden.

Сравниваются поля, у которых одно правильное значение. summary, urgency.reason,
deadline.raw, evidence и products[].raw_name пишутся свободно — их не сравниваем.
Строки сравниваются без учёта регистра, пробелов и вида кавычек и тире.
"""

from dataclasses import dataclass
from typing import Any

from extractor.checks import normalize_for_match

FIELDS = (
    "request_type",
    "company.name",
    "company.inn",
    "contact.email",
    "contact.phone",
    "products",
    "urgency.level",
    "deadline.date",
    "crm_client_id",
    "needs_review",
)


@dataclass(frozen=True)
class Mismatch:
    field: str
    got: Any
    expected: Any


def _value(card: dict[str, Any], field: str) -> Any:
    if field == "products":
        # Позиции без порядка: важны только SKU и количество.
        return sorted(
            f"{p['sku'] or '—'} × {p['quantity'] if p['quantity'] is not None else '—'}" for p in card["products"]
        )
    if field == "needs_review":
        return sorted({flag["field"] for flag in card["needs_review"]})
    value: Any = card
    for key in field.split("."):
        value = value.get(key) if value is not None else None
    return value


def _same(got: Any, expected: Any) -> bool:
    if isinstance(got, str) and isinstance(expected, str):
        return normalize_for_match(got) == normalize_for_match(expected)
    return got == expected


def compare(card: dict[str, Any], golden: dict[str, Any]) -> list[Mismatch]:
    """Расхождения карточки с эталоном; обе — в JSON-виде CrmCard."""
    mismatches = []
    for field in FIELDS:
        got, expected = _value(card, field), _value(golden, field)
        if not _same(got, expected):
            mismatches.append(Mismatch(field, got, expected))
    return mismatches
