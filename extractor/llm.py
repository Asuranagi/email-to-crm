"""Вызов модели через OpenRouter (OpenAI-совместимый API)."""

import logging
import time
from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI

from extractor.settings import ConfigurationError, Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LlmReply:
    content: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None
    latency_s: float


@dataclass
class Usage:
    """Суммарный расход по всем попыткам; cost_usd = None, если стоимость хоть раз не вернулась."""

    model: str
    attempts: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = 0.0
    latency_s: float = 0.0

    def add(self, reply: LlmReply) -> None:
        self.attempts += 1
        self.prompt_tokens += reply.prompt_tokens
        self.completion_tokens += reply.completion_tokens
        self.latency_s += reply.latency_s
        if reply.cost_usd is None or self.cost_usd is None:
            self.cost_usd = None
        else:
            self.cost_usd += reply.cost_usd


class LlmClient:
    def __init__(self, settings: Settings | None = None) -> None:
        settings = settings or get_settings()
        if missing := settings.missing_llm_settings():
            raise ConfigurationError(f"Не заданы переменные окружения: {', '.join(missing)}")
        assert settings.openrouter_api_key is not None and settings.openrouter_model is not None
        self.model = settings.openrouter_model
        self._client = AsyncOpenAI(
            api_key=settings.openrouter_api_key.get_secret_value(),
            base_url=settings.openrouter_base_url,
            timeout=settings.llm_timeout_s,
            # Повтор после таймаута ждёт ещё llm_timeout_s: с двумя повторами по умолчанию запрос висел бы втрое дольше.
            max_retries=1,
        )

    async def complete(self, messages: list[dict[str, str]], *, schema: dict[str, Any]) -> LlmReply:
        started = time.perf_counter()
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,  # type: ignore[arg-type]
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "crm_card", "strict": True, "schema": schema},
            },
            extra_body={
                "usage": {"include": True},
                # Только провайдеры со structured outputs. Поэтому никаких необязательных параметров
                # вроде temperature: если его не поддерживает ни один провайдер модели, OpenRouter ответит 404.
                "provider": {"require_parameters": True},
            },
        )
        latency = time.perf_counter() - started
        usage = response.usage
        cost = (usage.model_extra or {}).get("cost") if usage else None
        reply = LlmReply(
            content=response.choices[0].message.content or "",
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            cost_usd=float(cost) if cost is not None else None,
            latency_s=latency,
        )
        logger.info(
            "%s: %d вход + %d выход токенов, %.1f с, стоимость %s",
            self.model,
            reply.prompt_tokens,
            reply.completion_tokens,
            reply.latency_s,
            f"${reply.cost_usd:.5f}" if reply.cost_usd is not None else "неизвестна",
        )
        return reply

    async def close(self) -> None:
        await self._client.close()
