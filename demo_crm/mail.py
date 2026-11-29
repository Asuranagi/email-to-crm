"""Почта демо-CRM: входящие по IMAP и разбор письма для показа менеджеру."""

import email
import imaplib
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from typing import Any, Protocol


class MailboxError(Exception):
    pass


@dataclass(frozen=True)
class InboxMessage:
    uid: str
    raw: bytes


class Inbox(Protocol):
    def fetch_unseen(self, limit: int) -> list[InboxMessage]: ...

    def mark_seen(self, uids: list[str]) -> None: ...


class ImapInbox:
    """Письма читаются без отметки о прочтении; отмечает их mark_seen."""

    def __init__(self, host: str, user: str, password: str, folder: str = "INBOX") -> None:
        self.host = host
        self.user = user
        self._password = password
        self.folder = folder

    def fetch_unseen(self, limit: int) -> list[InboxMessage]:
        with self._connect() as imap:
            uids = self._command(imap, "SEARCH", None, "UNSEEN")[0].split()[:limit]
            messages = []
            for uid in uids:
                parts = self._command(imap, "FETCH", uid, "(BODY.PEEK[])")
                raw = next(part[1] for part in parts if isinstance(part, tuple))
                messages.append(InboxMessage(uid.decode(), raw))
            return messages

    def mark_seen(self, uids: list[str]) -> None:
        if not uids:
            return
        with self._connect() as imap:
            self._command(imap, "STORE", ",".join(uids), "+FLAGS", r"(\Seen)")

    def _connect(self) -> imaplib.IMAP4_SSL:
        try:
            imap = imaplib.IMAP4_SSL(self.host, timeout=30)
        except OSError as error:
            raise MailboxError(f"Нет соединения с {self.host}: {error}") from error
        try:
            imap.login(self.user, self._password)
            status, data = imap.select(self.folder)
        except imaplib.IMAP4.error as error:
            imap.logout()
            raise MailboxError(f"IMAP не пустил в ящик {self.user}: {_text(error)}") from error
        if status != "OK":
            imap.logout()
            raise MailboxError(f"Нет папки {self.folder}: {_text(data)}")
        return imap

    @staticmethod
    def _command(imap: imaplib.IMAP4_SSL, command: str, *args: Any) -> list[Any]:
        status, data = imap.uid(command, *args)
        if status != "OK":
            raise MailboxError(f"IMAP {command}: {_text(data)}")
        return data


def _text(value: Any) -> str:
    if isinstance(value, Exception):
        value = value.args[0] if value.args else value
    if isinstance(value, list):
        value = b" ".join(v for v in value if isinstance(v, bytes))
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value)


def as_text(raw: bytes) -> str:
    """Письмо строкой для поля raw в API.

    Восьмибитные части не в UTF-8 после пересборки уходят в base64 и не портятся.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return email.message_from_bytes(raw, policy=policy.compat32).as_string()


def describe(raw: bytes) -> dict[str, Any]:
    """Заголовки и текст письма для карточки в демо-CRM."""
    message: EmailMessage = email.message_from_bytes(raw, policy=policy.default)  # type: ignore[assignment]
    body = message.get_body(preferencelist=("plain", "html"))
    try:
        date = parsedate_to_datetime(str(message["Date"])).isoformat() if message["Date"] else None
    except (TypeError, ValueError):
        date = None
    return {
        "message_id": str(message["Message-ID"]).strip() if message["Message-ID"] else None,
        "from": str(message["From"] or ""),
        "reply_to": str(message["Reply-To"] or ""),
        "to": str(message["To"] or ""),
        "subject": str(message["Subject"] or ""),
        "date": date,
        "text": body.get_content().replace("\r\n", "\n") if body is not None else "",
        "text_is_html": body is not None and body.get_content_type() == "text/html",
    }
