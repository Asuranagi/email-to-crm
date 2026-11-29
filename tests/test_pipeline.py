import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from extractor import prompting
from extractor.checks import normalize_for_match
from extractor.llm import LlmReply
from extractor.parsing import parse_eml
from extractor.pipeline import ExtractionError, extract_card

DATA_DIR = Path(__file__).parent.parent / "data"
EMAILS = sorted((DATA_DIR / "emails").glob("*.eml"))
CODE_REASONS = {"ИНН не проходит контрольную сумму"}


class FakeLlm:
    model = "fake/model"

    def __init__(self, *replies: str) -> None:
        self._replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages: list[dict[str, str]], *, schema: dict[str, Any]) -> LlmReply:
        self.calls.append(messages)
        return LlmReply(self._replies.pop(0), prompt_tokens=1000, completion_tokens=200, cost_usd=0.001, latency_s=0.5)


@pytest.fixture(autouse=True)
def instructions(monkeypatch):
    monkeypatch.setattr(prompting, "load_instructions", lambda: "ИНСТРУКЦИЯ")


def _golden(email: Path) -> dict[str, Any]:
    return json.loads((DATA_DIR / "golden" / f"{email.stem}.json").read_text(encoding="utf-8"))


def _model_reply(golden: dict[str, Any]) -> dict[str, Any]:
    """Что должна вернуть модель, чтобы после кода получился эталон."""
    reply = {k: v for k, v in golden.items() if k != "crm_client_id"}
    reply["needs_review"] = [f for f in golden["needs_review"] if f["reason"] not in CODE_REASONS]
    phone = golden["contact"]["phone"]
    if phone:
        reply["contact"] = {**golden["contact"], "phone": f"+7 {phone[2:5]} {phone[5:8]}-{phone[8:10]}-{phone[10:12]}"}
    return reply


def _run(email: Path, *replies: dict[str, Any] | str):
    llm = FakeLlm(*(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in replies))
    return asyncio.run(extract_card(parse_eml(email.read_bytes()), llm)), llm


@pytest.mark.parametrize("email", EMAILS, ids=lambda p: p.stem)
def test_code_turns_model_reply_into_golden_card(email):
    golden = _golden(email)
    result, llm = _run(email, _model_reply(golden))
    assert result.card.model_dump(mode="json") == golden
    assert result.usage.attempts == 1

    system, user = llm.calls[0]
    assert system["content"].startswith("ИНСТРУКЦИЯ")
    assert "# Справочники" in system["content"] and "# Подсказки от кода" in system["content"]
    assert user["role"] == "user" and user["content"].startswith("От: ")


def test_retry_once_then_success():
    email = EMAILS[0]
    result, llm = _run(email, "не JSON", _model_reply(_golden(email)))
    assert result.usage.attempts == 2
    assert result.usage.cost_usd == pytest.approx(0.002)
    assert llm.calls[1][-1]["role"] == "user" and llm.calls[1][-2]["content"] == "не JSON"


def test_two_invalid_replies_raise():
    with pytest.raises(ExtractionError) as error:
        _run(EMAILS[0], "{}", '{"request_type": "lead"}')
    assert error.value.usage.attempts == 2


def test_unknown_sku_and_missing_quote_go_to_review():
    email = EMAILS[0]
    reply = _model_reply(_golden(email))
    reply["products"][0]["sku"] = "NB-FAKE-1"
    reply["evidence"].append({"field": "deadline", "quote": "поставка строго до 1 декабря"})
    card = _run(email, reply)[0].card
    assert card.products[0].sku is None
    flags = {(f.field, f.reason) for f in card.needs_review}
    assert ("products.sku", "SKU «NB-FAKE-1» нет в каталоге") in flags
    assert ("deadline", "цитата не найдена в письме: «поставка строго до 1 декабря»") in flags


def test_hallucinated_contact_data_goes_to_review():
    email = EMAILS[0]
    reply = _model_reply(_golden(email))
    reply["contact"]["phone"] = "+7 900 000-00-99"
    reply["company"]["inn"] = "0074390355"
    card = _run(email, reply)[0].card
    flags = {(f.field, f.reason) for f in card.needs_review}
    assert ("contact.phone", "такого телефона нет в письме") in flags
    assert ("company.inn", "такого ИНН нет в тексте письма") in flags


def test_quote_normalization_ignores_typography():
    text = "Счёт — на АО «Уралмашстрой»,\nИНН  0070651292"
    quote = 'счет - на АО "Уралмашстрой", ИНН 0070651292'
    assert normalize_for_match(quote) in normalize_for_match(text)
