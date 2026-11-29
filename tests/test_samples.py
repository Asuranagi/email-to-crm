import re
from email import message_from_bytes, policy
from pathlib import Path

import pytest

from extractor import resources
from extractor.checks import is_valid_inn
from extractor.schemas import CrmCard

DATA_DIR = Path(__file__).parent.parent / "data"
EMAILS = sorted((DATA_DIR / "emails").glob("*.eml"))
GOLDEN = sorted((DATA_DIR / "golden").glob("*.json"))


def _email_text(path: Path) -> str:
    msg = message_from_bytes(path.read_bytes(), policy=policy.default)
    body = msg.get_body(preferencelist=("plain",)).get_content()
    return "\n".join([str(msg["From"]), str(msg["Reply-To"] or ""), str(msg["Subject"]), body])


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def _golden(email: Path) -> CrmCard:
    path = DATA_DIR / "golden" / f"{email.stem}.json"
    return CrmCard.model_validate_json(path.read_text(encoding="utf-8"))


def test_every_email_has_golden():
    assert EMAILS
    assert {p.stem for p in GOLDEN} == {p.stem for p in EMAILS}


@pytest.mark.parametrize("email", EMAILS, ids=lambda p: p.stem)
def test_golden_evidence_quotes_are_in_email(email):
    text = _normalize(_email_text(email))
    for item in _golden(email).evidence:
        assert _normalize(item.quote) in text, item.quote


@pytest.mark.parametrize("email", EMAILS, ids=lambda p: p.stem)
def test_golden_card_is_consistent(email):
    card = _golden(email)
    assert len(card.summary) <= 300
    assert card.crm_client_id in {None, *(c["id"] for c in resources.clients())}
    inn_flagged = any(flag.field == "company.inn" for flag in card.needs_review)
    if card.company and card.company.inn:
        assert inn_flagged is not is_valid_inn(card.company.inn)


def test_no_real_contacts_in_test_data():
    files = [*EMAILS, *GOLDEN, resources.DICTIONARIES_DIR / "clients.csv"]
    text = "\n".join(p.read_text(encoding="utf-8") for p in files)
    for domain in re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", text):
        assert domain.endswith(".example"), domain
    for phone in re.findall(r"\+7[\d\s()-]{10,}", text):
        assert re.sub(r"\D", "", phone).startswith("790000000"), phone
    for inn in re.findall(r"\b\d{10}(?:\d{2})?\b", text):
        assert inn.startswith("00"), inn
