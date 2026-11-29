"""Карточки демо-CRM в одном JSON-файле."""

import json
import os
import threading
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()


class CardStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def all(self) -> list[dict[str, Any]]:
        with _LOCK:
            return self._load()

    def get(self, record_id: int) -> dict[str, Any] | None:
        return next((r for r in self.all() if r["id"] == record_id), None)

    def has_message_id(self, message_id: str) -> bool:
        return any(r["email"]["message_id"] == message_id for r in self.all())

    def add(self, record: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            records = self._load()
            record = {"id": max((r["id"] for r in records), default=0) + 1, **record}
            records.append(record)
            self._save(records)
            return record

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, records: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
