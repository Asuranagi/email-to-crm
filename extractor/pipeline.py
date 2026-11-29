"""Ядро: правила → промпт → модель → валидация → проверки → итоговая карточка."""

import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import ValidationError

from extractor import prompting, review, rules
from extractor.llm import LlmReply, Usage
from extractor.parsing import ParsedEmail
from extractor.schemas import CrmCard, LlmExtraction

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2


def _without_docs(node: Any, *, is_properties: bool = False) -> Any:
    """Схема без title и description: описания полей модель уже получает в промпте."""
    if isinstance(node, dict):
        return {
            key: _without_docs(value, is_properties=key == "properties")
            for key, value in node.items()
            if is_properties or key not in {"title", "description"}
        }
    if isinstance(node, list):
        return [_without_docs(item) for item in node]
    return node


LLM_SCHEMA = _without_docs(LlmExtraction.model_json_schema())


class Llm(Protocol):
    model: str

    async def complete(self, messages: list[dict[str, str]], *, schema: dict[str, Any]) -> LlmReply: ...


class ExtractionError(Exception):
    def __init__(self, message: str, usage: Usage) -> None:
        super().__init__(message)
        self.usage = usage


@dataclass(frozen=True)
class ExtractionResult:
    card: CrmCard
    usage: Usage


async def extract_card(email: ParsedEmail, llm: Llm) -> ExtractionResult:
    facts = rules.extract_facts(email)
    messages = prompting.build_messages(email, facts)
    email_text = messages[-1]["content"]
    usage = Usage(model=llm.model)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        reply = await llm.complete(messages, schema=LLM_SCHEMA)
        usage.add(reply)
        try:
            data = json.loads(reply.content)
            sanitize_flags = review.sanitize_llm_output(data)
            extraction = LlmExtraction.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as error:
            logger.warning("Попытка %d: ответ модели не прошёл валидацию: %s", attempt, error)
            if attempt == MAX_ATTEMPTS:
                raise ExtractionError(f"Ответ модели не прошёл валидацию за {MAX_ATTEMPTS} попытки: {error}", usage) from error
            messages = [
                *messages,
                {"role": "assistant", "content": reply.content},
                {"role": "user", "content": prompting.render_retry(str(error))},
            ]
            continue
        card = review.build_card(extraction, email_text=email_text, facts=facts, extra_flags=sanitize_flags)
        return ExtractionResult(card=card, usage=usage)

    raise AssertionError("unreachable")
