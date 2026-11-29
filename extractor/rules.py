"""Факты, которые надёжно достаются кодом: адреса, телефоны, ИНН, клиент в базе."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from extractor import resources
from extractor.checks import EMAIL_RE, is_valid_inn
from extractor.parsing import ParsedEmail

# Без +7/8 номер узнаётся только по коду города в скобках: иначе за телефон сойдут 10 цифр ИНН.
_PHONE_RE = re.compile(
    r"(?<![\d+])(?:(?:\+7|8)[\s\-(]*|\((?=\d{3}\)))(\d{3})[\s\-)]*(\d{3})[\s\-]*(\d{2})[\s\-]*(\d{2})(?!\d)"
    r"(?:[\s,]*(?:доб|доп|ext)\.?\s*(\d{1,6}))?",
    re.IGNORECASE,
)
_INN_RE = re.compile(r"ИНН(?:\s*/\s*КПП)?\s*[:№]?\s*(\d{12}|\d{10})(?!\d)", re.IGNORECASE)
_SIGNS = {"inn": "ИНН", "domain": "домен почты"}


@dataclass(frozen=True)
class Phone:
    raw: str
    normalized: str
    mobile: bool


@dataclass(frozen=True)
class Inn:
    value: str
    valid: bool


@dataclass(frozen=True)
class CodeFacts:
    sender_email: str
    emails: tuple[str, ...]
    phones: tuple[Phone, ...]
    inns: tuple[Inn, ...]
    reply_to_email: str | None = None


@dataclass(frozen=True)
class ClientMatch:
    client_id: str | None
    matched_by: str | None
    conflict: str | None = None


def extract_facts(email: ParsedEmail) -> CodeFacts:
    emails = [email.sender_email, email.distinct_reply_to, *(e.lower() for e in EMAIL_RE.findall(email.text))]
    phones = [
        Phone(
            raw=m.group(0).strip(),
            normalized=_format_phone(m),
            mobile=m.group(1).startswith("9") and m.group(5) is None,
        )
        for m in _PHONE_RE.finditer(email.text)
    ]
    inns = [Inn(value=m.group(1), valid=is_valid_inn(m.group(1))) for m in _INN_RE.finditer(email.text)]
    return CodeFacts(
        sender_email=email.sender_email,
        emails=_unique(e for e in emails if e),
        phones=_unique(phones),
        inns=_unique(inns),
        reply_to_email=email.distinct_reply_to,
    )


def normalize_phone(raw: str) -> str | None:
    """Российский номер в виде +7XXXXXXXXXX, добавочный — через « доб. »."""
    match = _PHONE_RE.search(raw)
    return _format_phone(match) if match else None


def email_domain(address: str) -> str:
    return address.rpartition("@")[2].lower()


def match_client(inns: Iterable[str], domains: Iterable[str], *, domains_first: bool = False) -> ClientMatch:
    """Клиент из clients.csv по ИНН и доменам почты в порядке их перечисления.

    По умолчанию ИНН важнее домена, с domains_first — наоборот. Если признаки указывают
    на разных клиентов, побеждает более важный, а расхождение уходит в conflict.
    """
    clients = resources.clients()
    by_inn = {c["inn"]: c["id"] for c in clients}
    by_domain = {c["email_domain"]: c["id"] for c in clients}
    public = resources.public_email_domains()

    found = {
        "inn": next((by_inn[i] for i in inns if i in by_inn), None),
        "domain": next((by_domain[d] for d in domains if d not in public and d in by_domain), None),
    }
    first, second = ("domain", "inn") if domains_first else ("inn", "domain")
    if found[first] and found[second] and found[first] != found[second]:
        conflict = f"{_SIGNS[first]} указывает на {found[first]}, а {_SIGNS[second]} — на {found[second]}"
        return ClientMatch(found[first], first, conflict)
    for sign in (first, second):
        if found[sign]:
            return ClientMatch(found[sign], sign)
    return ClientMatch(None, None)


def _format_phone(match: re.Match[str]) -> str:
    number = "+7" + "".join(match.group(1, 2, 3, 4))
    extension = match.group(5)
    return f"{number} доб. {extension}" if extension else number


def _unique[T](items: Iterable[T]) -> tuple[T, ...]:
    return tuple(dict.fromkeys(items))
