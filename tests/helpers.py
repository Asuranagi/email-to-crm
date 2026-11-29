import json
from pathlib import Path
from typing import Any

from extractor.llm import LlmReply

DATA_DIR = Path(__file__).parent.parent / "data"
EMAILS = sorted((DATA_DIR / "emails").glob("*.eml"))
SITE_FORM = DATA_DIR / "emails" / "06_site_form_reply_to.eml"
CODE_REASONS = {"ИНН не проходит контрольную сумму"}
API_KEY = "test-key"


class FakeLlm:
    model = "fake/model"

    def __init__(self, *replies: str | dict[str, Any] | Exception) -> None:
        self._replies = list(replies)
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages: list[dict[str, str]], *, schema: dict[str, Any]) -> LlmReply:
        self.calls.append(messages)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return LlmReply(content, prompt_tokens=1000, completion_tokens=200, cost_usd=0.001, latency_s=0.5)


def golden(email: Path) -> dict[str, Any]:
    return json.loads((DATA_DIR / "golden" / f"{email.stem}.json").read_text(encoding="utf-8"))


def model_reply(card: dict[str, Any]) -> dict[str, Any]:
    """Что должна вернуть модель, чтобы после кода получилась эта карточка."""
    reply = {k: v for k, v in card.items() if k != "crm_client_id"}
    reply["needs_review"] = [
        f for f in card["needs_review"] if f["reason"] not in CODE_REASONS and f["field"] != "crm_client_id"
    ]
    phone = card["contact"]["phone"]
    if phone:
        reply["contact"] = {**card["contact"], "phone": f"+7 {phone[2:5]} {phone[5:8]}-{phone[8:10]}-{phone[10:12]}"}
    return reply
