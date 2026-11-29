"""Проверки ответа модели и сборка итоговой карточки."""

from collections.abc import Sequence
from typing import Any

from extractor import resources, rules
from extractor.checks import is_valid_email, is_valid_inn, normalize_for_match
from extractor.rules import CodeFacts
from extractor.schemas import CrmCard, LlmExtraction, ReviewFlag

_QUOTE_PREVIEW = 60


def sanitize_llm_output(data: Any) -> list[ReviewFlag]:
    """Убирает из сырого ответа то, что код не принимает: SKU не из каталога, количество ≤ 0."""
    flags: list[ReviewFlag] = []
    products = data.get("products") if isinstance(data, dict) else None
    if not isinstance(products, list):
        return flags
    known_skus = set(resources.product_skus())
    for product in products:
        if not isinstance(product, dict):
            continue
        sku = product.get("sku")
        if sku is not None and sku not in known_skus:
            product["sku"] = None
            flags.append(ReviewFlag(field="products.sku", reason=f"SKU «{sku}» нет в каталоге"))
        quantity = product.get("quantity")
        if isinstance(quantity, int) and not isinstance(quantity, bool) and quantity <= 0:
            product["quantity"] = None
            flags.append(ReviewFlag(field="products.quantity", reason=f"количество {quantity} — не больше нуля"))
    return flags


def build_card(
    extraction: LlmExtraction,
    *,
    email_text: str,
    facts: CodeFacts,
    extra_flags: Sequence[ReviewFlag] = (),
) -> CrmCard:
    flags = [ReviewFlag(field=f.field, reason=f.reason) for f in extraction.needs_review]
    flags.extend(extra_flags)

    def flag(field: str, reason: str) -> None:
        if not any(f.field == field and f.reason == reason for f in flags):
            flags.append(ReviewFlag(field=field, reason=reason))

    text = normalize_for_match(email_text)
    for item in extraction.evidence:
        if normalize_for_match(item.quote) not in text:
            flag(item.field, f"цитата не найдена в письме: «{_preview(item.quote)}»")

    company = extraction.company
    if company and company.inn:
        if not is_valid_inn(company.inn):
            flag("company.inn", "ИНН не проходит контрольную сумму")
        if company.inn not in {inn.value for inn in facts.inns}:
            flag("company.inn", "такого ИНН нет в тексте письма")

    contact = extraction.contact
    if not is_valid_email(contact.email):
        flag("contact.email", "неверный формат email")
    elif contact.email.lower() not in facts.emails:
        flag("contact.email", "такого адреса нет в письме")

    phone = contact.phone
    if phone:
        normalized = rules.normalize_phone(phone)
        if normalized is None:
            flag("contact.phone", "не удалось привести к виду +7XXXXXXXXXX")
        else:
            phone = normalized
            if normalized not in {p.normalized for p in facts.phones}:
                flag("contact.phone", "такого телефона нет в письме")

    inn_candidates = [company.inn] if company and company.inn else []
    inn_candidates += [inn.value for inn in facts.inns]
    if facts.reply_to_email:
        addresses = [facts.reply_to_email, facts.sender_email, contact.email]
    else:
        addresses = [contact.email, facts.sender_email]
    match = rules.match_client(
        inns=[inn for inn in inn_candidates if is_valid_inn(inn)],
        domains=[rules.email_domain(address) for address in addresses],
        domains_first=facts.reply_to_email is not None,
    )
    if match.conflict:
        flag("crm_client_id", match.conflict)

    data = extraction.model_dump(mode="json", exclude={"needs_review"})
    data["contact"]["phone"] = phone
    data["crm_client_id"] = match.client_id
    data["needs_review"] = [f.model_dump() for f in flags]
    return CrmCard.model_validate(data)


def _preview(quote: str) -> str:
    return quote if len(quote) <= _QUOTE_PREVIEW else quote[: _QUOTE_PREVIEW - 1] + "…"
