"""Загрузка справочников из extractor/dictionaries."""

import csv
from functools import cache
from pathlib import Path
from typing import Any

import yaml

DICTIONARIES_DIR = Path(__file__).parent / "dictionaries"

# Служебные поля карточки: на них нельзя сослаться из evidence и needs_review.
_META_FIELDS = {"evidence", "needs_review"}


def _read_yaml(name: str) -> Any:
    with (DICTIONARIES_DIR / name).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _read_csv(name: str) -> list[dict[str, str]]:
    with (DICTIONARIES_DIR / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@cache
def fields_spec() -> dict[str, Any]:
    return _read_yaml("fields.yaml")


@cache
def request_types() -> list[dict[str, Any]]:
    return _read_yaml("request_types.yaml")["types"]


@cache
def urgency_spec() -> dict[str, Any]:
    return _read_yaml("urgency.yaml")


@cache
def products() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = _read_csv("products.csv")
    for row in rows:
        row["synonyms"] = [s.strip() for s in row["synonyms"].split(";") if s.strip()]
    return rows


@cache
def clients() -> list[dict[str, str]]:
    return _read_csv("clients.csv")


def request_type_codes() -> tuple[str, ...]:
    return tuple(t["code"] for t in request_types())


def urgency_codes() -> tuple[str, ...]:
    return tuple(level["code"] for level in urgency_spec()["levels"])


def product_skus() -> tuple[str, ...]:
    return tuple(p["sku"] for p in products())


def field_paths(*, include_code: bool) -> tuple[str, ...]:
    """Пути полей карточки: company, company.inn, products.sku и т. д."""
    paths: list[str] = []
    for field in fields_spec()["fields"]:
        if field["name"] in _META_FIELDS:
            continue
        if field["filled_by"] == "code" and not include_code:
            continue
        paths.append(field["name"])
        paths.extend(f"{field['name']}.{sub['name']}" for sub in field.get("fields", []))
    return tuple(paths)
