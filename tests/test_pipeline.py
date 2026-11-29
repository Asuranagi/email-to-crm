import asyncio
from pathlib import Path
from typing import Any

import pytest

from extractor import prompting
from extractor.checks import normalize_for_match
from extractor.parsing import parse_eml
from extractor.pipeline import ExtractionError, extract_card
from tests.helpers import EMAILS, FakeLlm, golden, model_reply


@pytest.fixture(autouse=True)
def instructions(monkeypatch):
    monkeypatch.setattr(prompting, "load_instructions", lambda: "ИНСТРУКЦИЯ")


def _run(email: Path, *replies: dict[str, Any] | str):
    llm = FakeLlm(*replies)
    return asyncio.run(extract_card(parse_eml(email.read_bytes()), llm)), llm


@pytest.mark.parametrize("email", EMAILS, ids=lambda p: p.stem)
def test_code_turns_model_reply_into_golden_card(email):
    card = golden(email)
    result, llm = _run(email, model_reply(card))
    assert result.card.model_dump(mode="json") == card
    assert result.usage.attempts == 1

    system, user = llm.calls[0]
    assert system["content"].startswith("ИНСТРУКЦИЯ")
    assert "# Справочники" in system["content"] and "# Подсказки от кода" in system["content"]
    assert user["role"] == "user" and user["content"].startswith("От: ")


def test_retry_once_then_success():
    email = EMAILS[0]
    result, llm = _run(email, "не JSON", model_reply(golden(email)))
    assert result.usage.attempts == 2
    assert result.usage.cost_usd == pytest.approx(0.002)
    assert llm.calls[1][-1]["role"] == "user" and llm.calls[1][-2]["content"] == "не JSON"


def test_two_invalid_replies_raise():
    with pytest.raises(ExtractionError) as error:
        _run(EMAILS[0], "{}", '{"request_type": "lead"}')
    assert error.value.usage.attempts == 2


def test_unknown_sku_and_missing_quote_go_to_review():
    email = EMAILS[0]
    reply = model_reply(golden(email))
    reply["products"][0]["sku"] = "NB-FAKE-1"
    reply["evidence"].append({"field": "deadline", "quote": "поставка строго до 1 декабря"})
    card = _run(email, reply)[0].card
    assert card.products[0].sku is None
    flags = {(f.field, f.reason) for f in card.needs_review}
    assert ("products.sku", "SKU «NB-FAKE-1» нет в каталоге") in flags
    assert ("deadline", "цитата не найдена в письме: «поставка строго до 1 декабря»") in flags


def test_hallucinated_contact_data_goes_to_review():
    email = EMAILS[0]
    reply = model_reply(golden(email))
    reply["contact"]["phone"] = "+7 900 000-00-99"
    reply["company"]["inn"] = "0074390355"
    card = _run(email, reply)[0].card
    flags = {(f.field, f.reason) for f in card.needs_review}
    assert ("contact.phone", "такого телефона нет в письме") in flags
    assert ("company.inn", "такого ИНН нет в тексте письма") in flags


def test_schema_for_model_has_no_docs():
    from extractor.pipeline import LLM_SCHEMA

    assert "description" not in str(LLM_SCHEMA)
    assert list(LLM_SCHEMA["properties"])[0] == "request_type"


def test_quote_normalization_ignores_typography():
    text = "Счёт — на АО «Уралмашстрой»,\nИНН  0070651292"
    quote = 'счет - на АО "Уралмашстрой", ИНН 0070651292'
    assert normalize_for_match(quote) in normalize_for_match(text)
