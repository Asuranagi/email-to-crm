import asyncio
from pathlib import Path
from typing import Any

import pytest

from extractor import prompting
from extractor.checks import normalize_for_match
from extractor.parsing import parse_eml
from extractor.pipeline import ExtractionError, extract_card
from tests.helpers import EMAILS, SITE_FORM, FakeLlm, golden, model_reply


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


def test_reply_to_is_shown_to_model_only_when_it_differs():
    _, llm = _run(SITE_FORM, model_reply(golden(SITE_FORM)))
    system, user = llm.calls[0]
    reply_to = "Марина Осипова <m.osipova@pixel-studio.example>"
    assert f"- Ответить: {reply_to} — заголовок Reply-To" in system["content"]
    assert user["content"].startswith(f"От: Сайт СтекПро <noreply@stekpro.example>\nОтветить: {reply_to}\nКому:")

    _, llm = _run(EMAILS[0], model_reply(golden(EMAILS[0])))
    system, user = llm.calls[0]
    assert "\n- Ответить:" not in system["content"] and "Ответить:" not in user["content"]


def test_auto_submitted_hint_does_not_decide_type():
    _, llm = _run(SITE_FORM, model_reply(golden(SITE_FORM)))
    hint = next(line for line in llm.calls[0][0]["content"].splitlines() if "Auto-Submitted" in line)
    assert "заявки с сайта" in hint and "определяй по содержанию" in hint

    _, llm = _run(EMAILS[0], model_reply(golden(EMAILS[0])))
    assert "Auto-Submitted" not in llm.calls[0][0]["content"]


def test_client_is_found_by_reply_to_even_if_model_picks_noreply():
    reply = model_reply(golden(SITE_FORM))
    reply["contact"]["email"] = "noreply@stekpro.example"
    card = _run(SITE_FORM, reply)[0].card
    assert card.crm_client_id == "CL-006"
    assert card.needs_review == []


def test_reply_to_beats_inn_and_conflict_goes_to_review():
    reply = model_reply(golden(SITE_FORM))
    reply["company"]["inn"] = "0070651292"
    card = _run(SITE_FORM, reply)[0].card
    assert card.crm_client_id == "CL-006"
    flags = {(f.field, f.reason) for f in card.needs_review}
    assert ("crm_client_id", "домен почты указывает на CL-006, а ИНН — на CL-007") in flags


def test_schema_for_model_has_no_docs():
    from extractor.pipeline import LLM_SCHEMA

    assert "description" not in str(LLM_SCHEMA)
    assert list(LLM_SCHEMA["properties"])[0] == "request_type"


def test_quote_normalization_ignores_typography():
    text = "Счёт — на АО «Уралмашстрой»,\nИНН  0070651292"
    quote = 'счет - на АО "Уралмашстрой", ИНН 0070651292'
    assert normalize_for_match(quote) in normalize_for_match(text)
