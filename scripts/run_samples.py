"""Прогоняет письма из data/emails через ядро, кладёт карточки в outputs/ и сверяет их с data/golden.

Запуск из корня проекта: uv run python -m scripts.run_samples
"""

import asyncio
import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from extractor import prompting
from extractor.llm import LlmClient, Usage
from extractor.parsing import parse_eml
from extractor.pipeline import ExtractionError, extract_card
from scripts.compare import FIELDS, Mismatch, compare

ROOT = Path(__file__).resolve().parent.parent
EMAILS_DIR = ROOT / "data" / "emails"
GOLDEN_DIR = ROOT / "data" / "golden"
OUTPUTS_DIR = ROOT / "outputs"


def _cost(usage: Usage | None) -> str:
    if usage is None or usage.cost_usd is None:
        return "—"
    return f"${usage.cost_usd:.5f}"


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _print_comparison(compared: list[tuple[str, list[Mismatch]]], failed: int) -> None:
    print("\nРасхождения с эталоном (raw_name, summary, urgency.reason, deadline.raw и evidence не сравниваются):")
    for name, mismatches in compared:
        for m in mismatches:
            print(f"  {name}: {m.field} — модель {_show(m.got)}, эталон {_show(m.expected)}")
    if not any(mismatches for _, mismatches in compared):
        print("  нет")

    print(f"\nСовпадение по полям, писем: {len(compared)}" + (f" (ещё {failed} не обработано)" if failed else ""))
    for field in FIELDS:
        matched = sum(all(m.field != field for m in mismatches) for _, mismatches in compared)
        print(f"  {field:16} {matched}/{len(compared)}")
    matched = sum(len(FIELDS) - len(mismatches) for _, mismatches in compared)
    print(f"  {'всего':16} {matched}/{len(FIELDS) * len(compared)}")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    prompting.load_instructions()
    OUTPUTS_DIR.mkdir(exist_ok=True)
    llm = LlmClient()
    rows: list[tuple[str, str, Usage | None, list[Mismatch] | None]] = []
    try:
        for path in sorted(EMAILS_DIR.glob("*.eml")):
            email = parse_eml(path.read_bytes())
            usage: Usage | None = None
            mismatches: list[Mismatch] | None = None
            try:
                result = await extract_card(email, llm)
            except Exception as error:  # один сбой не должен останавливать прогон остальных писем
                logging.exception("%s: ошибка обработки", path.name)
                usage = error.usage if isinstance(error, ExtractionError) else None
                output: dict[str, Any] = {"error": f"{type(error).__name__}: {error}"}
                summary = "ОШИБКА"
            else:
                usage = result.usage
                card = result.card
                output = {"card": card.model_dump(mode="json")}
                golden = GOLDEN_DIR / f"{path.stem}.json"
                if golden.is_file():
                    mismatches = compare(output["card"], json.loads(golden.read_text(encoding="utf-8")))
                    output["mismatches"] = [asdict(m) for m in mismatches]
                summary = (
                    f"{card.request_type}, срочность {card.urgency.level}, "
                    f"клиент {card.crm_client_id or 'новый'}, на проверку {len(card.needs_review)}"
                )
            if usage is not None:
                output["usage"] = asdict(usage)
            target = OUTPUTS_DIR / f"{path.stem}.json"
            target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rows.append((path.stem, summary, usage, mismatches))
    finally:
        await llm.close()

    print()
    for name, summary, usage, mismatches in rows:
        timing = f"{usage.latency_s:5.1f} с, {usage.attempts} попытк." if usage else "—"
        tokens = f"{usage.prompt_tokens}+{usage.completion_tokens} ток." if usage else "—"
        golden = f"эталон {len(FIELDS) - len(mismatches)}/{len(FIELDS)}" if mismatches is not None else "—"
        print(f"{name:32} {summary:60} {golden:14} {timing:20} {tokens:16} {_cost(usage)}")
    usages = [u for _, _, u, _ in rows if u]
    total_cost = None if any(u.cost_usd is None for u in usages) else sum(u.cost_usd or 0 for u in usages)
    print(
        f"\nИтого: {len(rows)} писем, {sum(u.latency_s for u in usages):.1f} с, "
        f"стоимость {f'${total_cost:.5f}' if total_cost is not None else 'неизвестна'}"
    )
    compared = [(name, mismatches) for name, _, _, mismatches in rows if mismatches is not None]
    if compared:
        _print_comparison(compared, failed=sum(summary == "ОШИБКА" for _, summary, _, _ in rows))


if __name__ == "__main__":
    asyncio.run(main())
