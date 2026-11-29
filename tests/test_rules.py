import pytest

from extractor.parsing import from_fields
from extractor.rules import Inn, extract_facts, match_client, normalize_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+7 (900) 000-00-11", "+79000000011"),
        ("8 900 000 00 11", "+79000000011"),
        ("+79000000011", "+79000000011"),
        ("Тел.: +7 900 000-00-10, доб. 215", "+79000000010 доб. 215"),
        ("+7 495 000-00-12 доб.7", "+74950000012 доб. 7"),
        ("(495) 000-00-12", "+74950000012"),
        ("ИНН 0074390355", None),
        ("ИНН (0074390355)", None),
        ("2000 м²", None),
        ("+1 202 555 0100", None),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_extract_facts():
    email = from_fields(
        sender="Анна <A.Petrova@Client.example>",
        body=(
            "Счёт № 1234567890 оплатим завтра.\n"
            "ИНН 0055292578, ИНН/КПП 0007542207/770101001\n"
            "Моб.: 8 (900) 000-00-11, офис +7 495 000-00-12 доб. 3\n"
            "Копия: boss@client.example"
        ),
    )
    facts = extract_facts(email)
    assert facts.sender_email == "a.petrova@client.example"
    assert facts.emails == ("a.petrova@client.example", "boss@client.example")
    assert facts.inns == (Inn("0055292578", True), Inn("0007542207", False))
    assert [(p.normalized, p.mobile) for p in facts.phones] == [
        ("+79000000011", True),
        ("+74950000012 доб. 3", False),
    ]


def test_reply_to_address_is_a_fact():
    email = from_fields(
        sender="Сайт <noreply@stekpro.example>", reply_to="Марина <M.Osipova@pixel-studio.example>", body="Текст"
    )
    facts = extract_facts(email)
    assert facts.reply_to_email == "m.osipova@pixel-studio.example"
    assert facts.emails == ("noreply@stekpro.example", "m.osipova@pixel-studio.example")


def test_match_client_domains_first():
    match = match_client(inns=["0070651292"], domains=["stekpro.example", "pixel-studio.example"], domains_first=True)
    assert (match.client_id, match.matched_by) == ("CL-006", "domain")
    assert match.conflict == "домен почты указывает на CL-006, а ИНН — на CL-007"


def test_match_client_domains_first_falls_back_to_inn():
    match = match_client(inns=["0070651292"], domains=["stekpro.example", "gmail.com"], domains_first=True)
    assert (match.client_id, match.matched_by, match.conflict) == ("CL-007", "inn", None)


def test_match_client_by_inn_first():
    match = match_client(inns=["0070651292"], domains=["uralmashstroy.example"])
    assert (match.client_id, match.matched_by, match.conflict) == ("CL-007", "inn", None)


def test_match_client_by_domain():
    match = match_client(inns=[], domains=["stekpro.example", "hlebdom.example"])
    assert (match.client_id, match.matched_by) == ("CL-008", "domain")


def test_match_client_ignores_public_domains_and_unknown():
    assert match_client(inns=["0055292578"], domains=["gmail.com"]).client_id is None


def test_match_client_conflict_prefers_inn():
    match = match_client(inns=["0070651292"], domains=["hlebdom.example"])
    assert match.client_id == "CL-007"
    assert match.conflict == "ИНН указывает на CL-007, а домен почты — на CL-008"
