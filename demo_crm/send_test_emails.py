"""Отправляет тестовые письма из data/emails в ящик демо-CRM со второго ящика по SMTP.

Запуск: uv run python -m demo_crm.send_test_emails [--dry-run] [--to адрес] [файлы.eml ...]

Яндекс не отправляет письма с чужим адресом в From, поэтому адрес отправителя
заменяется на SENDER_EMAIL, а имя остаётся. Исходный адрес уходит в Reply-To,
если Reply-To в письме ещё нет; сервис ищет клиента сначала по нему.
Message-ID каждый раз новый, чтобы повторная отправка не считалась дублем.
Дата и остальные заголовки (например Auto-Submitted) остаются из файла.
"""

import argparse
import email
import smtplib
import sys
import time
from email import policy
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from demo_crm.settings import ENV_FILE, ROOT, DemoSettings

EMAILS_DIR = ROOT / "data" / "emails"


class SenderSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", env_prefix="SENDER_", env_ignore_empty=True, extra="ignore"
    )

    email: str | None = None
    password: SecretStr | None = None
    smtp_host: str = "smtp.yandex.ru"
    smtp_port: int = 465


def prepare(raw: bytes, *, sender: str, recipient: str) -> EmailMessage:
    message: EmailMessage = email.message_from_bytes(raw, policy=policy.default)  # type: ignore[assignment]
    # В файлах кириллица в заголовках без RFC 2047: без пересоздания она уйдёт как unknown-8bit.
    for name, value in message.raw_items():
        if not value.isascii():
            message.replace_header(name, str(message[name]))
    original = message["From"].addresses[0]
    message.replace_header("From", Address(original.display_name, addr_spec=sender))
    message.replace_header("To", recipient)
    message.replace_header("Message-ID", make_msgid(domain=sender.rpartition("@")[2]))
    if message["Reply-To"] is None:
        message["Reply-To"] = original
    return message


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*", type=Path, help="по умолчанию все письма из data/emails")
    parser.add_argument("--to", help="получатель, по умолчанию DEMO_IMAP_USER")
    parser.add_argument("--dry-run", action="store_true", help="показать заголовки и ничего не отправлять")
    args = parser.parse_args()

    files = args.files or sorted(EMAILS_DIR.glob("*.eml"))
    sender = SenderSettings()
    recipient = args.to or DemoSettings().imap_user
    missing = [name for name, value in (("SENDER_EMAIL", sender.email), ("DEMO_IMAP_USER или --to", recipient))
               if not value]
    if not args.dry_run and not sender.password:
        missing.append("SENDER_PASSWORD")
    if missing:
        print(f"Не хватает настроек в .env: {', '.join(missing)}", file=sys.stderr)
        return 1
    assert sender.email and recipient

    messages = [(path, prepare(path.read_bytes(), sender=sender.email, recipient=recipient)) for path in files]
    if args.dry_run:
        for path, message in messages:
            print(f"== {path.name}")
            for header in ("From", "Reply-To", "To", "Subject", "Date", "Message-ID", "Auto-Submitted"):
                if message[header]:
                    print(f"{header}: {message[header]}")
        return 0

    assert sender.password
    try:
        with smtplib.SMTP_SSL(sender.smtp_host, sender.smtp_port, timeout=30) as smtp:
            smtp.login(sender.email, sender.password.get_secret_value())
            options = ["BODY=8BITMIME"] if smtp.has_extn("8bitmime") else []
            for i, (path, message) in enumerate(messages):
                if i:
                    time.sleep(1)
                smtp.send_message(message, from_addr=sender.email, to_addrs=[recipient], mail_options=options)
                print(f"отправлено: {path.name} — {message['Subject']}")
    except smtplib.SMTPAuthenticationError as error:
        print(f"SMTP не принял логин {sender.email}: {error.smtp_error.decode(errors='replace')}\n"
              "Нужен пароль приложения для почты, а не пароль от аккаунта.", file=sys.stderr)
        return 1
    except (smtplib.SMTPException, OSError) as error:
        print(f"Ошибка SMTP: {error}", file=sys.stderr)
        return 1
    print(f"Готово: {len(messages)} писем на {recipient}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
