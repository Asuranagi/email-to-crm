"""Разбор входящего письма: .eml или отдельные поля from/subject/body."""

import re
from dataclasses import dataclass
from datetime import datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser


@dataclass(frozen=True)
class ParsedEmail:
    sender: str
    sender_email: str
    sender_name: str
    to: str
    subject: str
    date: datetime | None
    message_id: str | None
    text: str
    auto_submitted: bool = False
    reply_to: str = ""
    reply_to_email: str = ""

    @property
    def distinct_reply_to(self) -> str | None:
        """Адрес из Reply-To, если он есть и отличается от From: так приходят заявки с сайта и из тикет-систем."""
        return self.reply_to_email if self.reply_to_email not in ("", self.sender_email) else None


def parse_eml(raw: bytes) -> ParsedEmail:
    msg = message_from_bytes(raw, policy=policy.default)
    assert isinstance(msg, EmailMessage)
    plain = msg.get_body(preferencelist=("plain",))
    html = msg.get_body(preferencelist=("html",))
    return from_fields(
        sender=str(msg.get("From", "")),
        reply_to=str(msg.get("Reply-To", "")),
        to=str(msg.get("To", "")),
        subject=str(msg.get("Subject", "")),
        date=str(msg.get("Date", "")) or None,
        message_id=str(msg.get("Message-ID", "")) or None,
        body=_part_text(plain) if plain else None,
        html=_part_text(html) if html else None,
        auto_submitted=str(msg.get("Auto-Submitted", "no")).strip().lower() != "no",
    )


def from_fields(
    *,
    sender: str,
    subject: str = "",
    body: str | None = None,
    html: str | None = None,
    to: str = "",
    date: str | datetime | None = None,
    message_id: str | None = None,
    auto_submitted: bool = False,
    reply_to: str = "",
) -> ParsedEmail:
    name, address = parseaddr(sender)
    text = body if body and body.strip() else html_to_text(html or "")
    return ParsedEmail(
        sender=sender.strip(),
        sender_email=address.lower(),
        sender_name=name,
        to=to.strip(),
        subject=subject.strip(),
        date=_parse_date(date),
        message_id=message_id,
        text=_tidy(text),
        auto_submitted=auto_submitted,
        reply_to=reply_to.strip(),
        reply_to_email=parseaddr(reply_to)[1].lower(),
    )


def html_to_text(html: str) -> str:
    parser = _HtmlToText()
    parser.feed(html)
    parser.close()
    return _tidy("\n".join(line.strip() for line in "".join(parser.parts).split("\n")))


class _HtmlToText(HTMLParser):
    _BLOCK_TAGS = {
        "p", "div", "br", "tr", "li", "ul", "ol", "table", "blockquote",
        "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer",
    }
    _SKIP_TAGS = {"script", "style", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
        elif tag in self._BLOCK_TAGS:
            self.parts.append("\n")
            if tag == "li":
                self.parts.append("- ")
        elif tag == "td":
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(re.sub(r"\s+", " ", data))


def _part_text(part: EmailMessage) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):
        payload = part.get_payload(decode=True)
        raw = payload if isinstance(payload, bytes) else b""
        return raw.decode(part.get_content_charset() or "utf-8", errors="replace")


def _parse_date(value: str | datetime | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()
