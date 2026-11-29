from email.message import EmailMessage
from pathlib import Path

from extractor.parsing import from_fields, html_to_text, parse_eml

EMAILS_DIR = Path(__file__).parent.parent / "data" / "emails"


def test_parse_eml_headers_and_body():
    email = parse_eml((EMAILS_DIR / "03_forwarded_chain.eml").read_bytes())
    assert email.sender_email == "i.belova@stekpro.example"
    assert email.sender_name == "Ирина Белова"
    assert email.subject == "Fwd: FW: Серверы для нового ЦОД"
    assert email.date is not None and email.date.isoformat() == "2026-11-27T09:30:00+03:00"
    assert "Пересылаемое сообщение" in email.text
    assert not email.auto_submitted


def test_reply_to_header():
    email = parse_eml((EMAILS_DIR / "06_site_form_reply_to.eml").read_bytes())
    assert email.sender_email == "noreply@stekpro.example"
    assert email.reply_to == "Марина Осипова <m.osipova@pixel-studio.example>"
    assert email.distinct_reply_to == "m.osipova@pixel-studio.example"


def test_reply_to_equal_to_sender_is_not_distinct():
    email = from_fields(sender="Анна <a@x.example>", reply_to="A <A@X.example>", body="Текст")
    assert email.reply_to_email == "a@x.example" and email.distinct_reply_to is None
    assert from_fields(sender="a@x.example", body="Текст").distinct_reply_to is None


def test_auto_submitted_header():
    assert parse_eml((EMAILS_DIR / "05_autoreply_not_lead.eml").read_bytes()).auto_submitted
    # Ловушка: заявка с формы сайта тоже автоматическая, но это заказ, а не автоответ.
    assert parse_eml((EMAILS_DIR / "06_site_form_reply_to.eml").read_bytes()).auto_submitted


def test_html_only_eml_is_converted_to_text():
    msg = EmailMessage()
    msg["From"] = "Иван <ivan@test.example>"
    msg["Subject"] = "Заказ"
    msg.set_content("<p>Нужно&nbsp;<b>5</b> ноутбуков</p><ul><li>до пятницы</li></ul>", subtype="html")
    email = parse_eml(msg.as_bytes())
    assert email.text == "Нужно 5 ноутбуков\n\n- до пятницы"


def test_html_to_text_drops_scripts_and_keeps_lines():
    html = "<html><head><style>p{}</style></head><body>Строка 1<br>Строка 2<script>x()</script>" \
           "<table><tr><td>ИНН</td><td>0055292578</td></tr></table></body></html>"
    assert html_to_text(html) == "Строка 1\nСтрока 2\n\nИНН 0055292578"


def test_from_fields_prefers_plain_text():
    email = from_fields(sender="Ольга <o@x.example>", subject=" Тема ", body="Текст\r\n\r\n\r\n\r\nещё", html="<p>HTML</p>")
    assert (email.sender_email, email.subject, email.text) == ("o@x.example", "Тема", "Текст\n\nещё")
    assert email.date is None
