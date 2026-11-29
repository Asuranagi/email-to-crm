"""Сообщения для модели: инструкция со справочниками и подсказками кода, письмо — отдельно."""

from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from extractor import resources
from extractor.parsing import ParsedEmail
from extractor.rules import CodeFacts
from extractor.settings import ConfigurationError

PROMPTS_DIR = Path(__file__).parent / "prompts"
INSTRUCTIONS_PATH = PROMPTS_DIR / "extract.md"


@cache
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(PROMPTS_DIR),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
        autoescape=False,
    )


def instructions_exist() -> bool:
    return INSTRUCTIONS_PATH.is_file()


def load_instructions() -> str:
    if not instructions_exist():
        raise ConfigurationError(f"Нет файла промпта {INSTRUCTIONS_PATH.relative_to(PROMPTS_DIR.parent.parent)}")
    return INSTRUCTIONS_PATH.read_text(encoding="utf-8").strip()


def build_messages(email: ParsedEmail, facts: CodeFacts) -> list[dict[str, str]]:
    context = _env().get_template("context.md.j2").render(
        fields_spec=resources.fields_spec(),
        request_types=resources.request_types(),
        urgency=resources.urgency_spec(),
        products=resources.products(),
        email=email,
        facts=facts,
    )
    return [
        {"role": "system", "content": f"{load_instructions()}\n\n{context.strip()}"},
        {"role": "user", "content": render_email(email)},
    ]


def render_email(email: ParsedEmail) -> str:
    return _env().get_template("email.md.j2").render(email=email).strip()


def render_retry(error: str) -> str:
    return _env().get_template("retry.md.j2").render(error=error).strip()
