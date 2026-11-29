import asyncio
import json

import httpx2
from openai import AsyncOpenAI

from extractor.llm import LlmClient
from extractor.settings import Settings

COMPLETION = {
    "id": "gen-1",
    "object": "chat.completion",
    "created": 0,
    "model": "fake/model",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12, "cost": 0.0001},
}


def test_request_requires_structured_outputs_and_sends_no_temperature():
    sent: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.update(json.loads(request.content))
        return httpx2.Response(200, json=COMPLETION)

    llm = LlmClient(Settings(_env_file=None, openrouter_api_key="x", openrouter_model="fake/model"))
    llm._client = AsyncOpenAI(
        api_key="x",
        base_url="https://openrouter.test/api/v1",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
    )
    reply = asyncio.run(llm.complete([{"role": "user", "content": "Письмо"}], schema={"type": "object"}))

    assert sent["provider"] == {"require_parameters": True}
    assert sent["response_format"]["type"] == "json_schema"
    assert "temperature" not in sent
    assert (reply.content, reply.prompt_tokens, reply.cost_usd) == ("{}", 10, 0.0001)
