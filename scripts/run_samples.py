"""Прогоняет письма из data/emails через ядро и кладёт карточки в outputs/.

Запуск из корня проекта: uv run python -m scripts.run_samples
"""

import asyncio
import json
import logging
from dataclasses import asdict
from pathlib import Path

from extractor import prompting
from extractor.llm import LlmClient, Usage
from extractor.parsing import parse_eml
from extractor.pipeline import ExtractionError, extract_card

ROOT = Path(__file__).resolve().parent.parent
EMAILS_DIR = ROOT / "data" / "emails"
OUTPUTS_DIR = ROOT / "outputs"


def _cost(usage: Usage | None) -> str:
    if usage is None or usage.cost_usd is None:
        return "—"
    return f"${usage.cost_usd:.5f}"


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    prompting.load_instructions()
    OUTPUTS_DIR.mkdir(exist_ok=True)
    llm = LlmClient()
    rows: list[tuple[str, str, Usage | None]] = []
    try:
        for path in sorted(EMAILS_DIR.glob("*.eml")):
            email = parse_eml(path.read_bytes())
            usage: Usage | None = None
            try:
                result = await extract_card(email, llm)
            except Exception as error:  # один сбой не должен останавливать прогон остальных писем
                logging.exception("%s: ошибка обработки", path.name)
                usage = error.usage if isinstance(error, ExtractionError) else None
                output = {"error": f"{type(error).__name__}: {error}"}
                summary = "ОШИБКА"
            else:
                usage = result.usage
                card = result.card
                output = {"card": card.model_dump(mode="json")}
                summary = (
                    f"{card.request_type}, срочность {card.urgency.level}, "
                    f"клиент {card.crm_client_id or 'новый'}, на проверку {len(card.needs_review)}"
                )
            if usage is not None:
                output["usage"] = asdict(usage)
            target = OUTPUTS_DIR / f"{path.stem}.json"
            target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rows.append((path.stem, summary, usage))
    finally:
        await llm.close()

    print()
    for name, summary, usage in rows:
        timing = f"{usage.latency_s:5.1f} с, {usage.attempts} попытк." if usage else "—"
        tokens = f"{usage.prompt_tokens}+{usage.completion_tokens} ток." if usage else "—"
        print(f"{name:32} {summary:60} {timing:20} {tokens:16} {_cost(usage)}")
    usages = [u for _, _, u in rows if u]
    total_cost = None if any(u.cost_usd is None for u in usages) else sum(u.cost_usd or 0 for u in usages)
    print(
        f"\nИтого: {len(rows)} писем, {sum(u.latency_s for u in usages):.1f} с, "
        f"стоимость {f'${total_cost:.5f}' if total_cost is not None else 'неизвестна'}"
    )


if __name__ == "__main__":
    asyncio.run(main())
