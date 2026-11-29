from types import NoneType
from typing import Any, get_args, get_origin

import pytest
from pydantic import BaseModel

from extractor import resources
from extractor.checks import is_valid_inn
from extractor.schemas import CrmCard, LlmExtraction

CATEGORIES = {
    "Ноутбуки",
    "Мониторы",
    "Серверы и СХД",
    "Сетевое оборудование",
    "Лицензии ПО",
    "Сервисные контракты",
}


def _nested_model(annotation: Any) -> type[BaseModel] | None:
    for arg in (annotation, *get_args(annotation)):
        if get_origin(arg) is None and isinstance(arg, type) and issubclass(arg, BaseModel):
            return arg
    return None


def _assert_matches_spec(model: type[BaseModel], spec: list[dict[str, Any]]) -> None:
    assert list(model.model_fields) == [f["name"] for f in spec], model.__name__
    for f in spec:
        annotation = model.model_fields[f["name"]].annotation
        if not f["type"].startswith("list"):
            nullable = NoneType in get_args(annotation)
            assert nullable is not f["required"], f"{model.__name__}.{f['name']}"
        if "fields" in f:
            nested = _nested_model(annotation)
            assert nested is not None, f"{model.__name__}.{f['name']}"
            _assert_matches_spec(nested, f["fields"])


def test_crm_card_matches_fields_yaml():
    _assert_matches_spec(CrmCard, resources.fields_spec()["fields"])


def test_llm_extraction_has_no_code_fields():
    spec = [f for f in resources.fields_spec()["fields"] if f["filled_by"] != "code"]
    _assert_matches_spec(LlmExtraction, spec)


def test_text_rules_are_plain_strings():
    texts = [*resources.fields_spec()["rules"], *resources.urgency_spec()["rules"]]
    for level in resources.urgency_spec()["levels"]:
        texts += level["criteria"] + level["examples"]
    for request_type in resources.request_types():
        texts += request_type["examples"]
    assert all(isinstance(t, str) for t in texts)


def test_enum_dictionaries():
    assert resources.urgency_codes() == ("high", "medium", "low")
    assert {"other", "not_lead"} <= set(resources.request_type_codes())


def test_products_catalog():
    products = resources.products()
    assert len(products) == 25
    assert len({p["sku"] for p in products}) == 25
    assert {p["category"] for p in products} == CATEGORIES
    assert all(p["synonyms"] for p in products)


def test_clients_base():
    clients = resources.clients()
    assert len(clients) == 12
    for key in ("id", "inn", "email_domain"):
        assert len({c[key] for c in clients}) == 12, key
    assert all(c["email_domain"].endswith(".example") for c in clients)


@pytest.mark.parametrize("client", resources.clients(), ids=lambda c: c["id"])
def test_client_inn_checksum(client):
    assert is_valid_inn(client["inn"])


@pytest.mark.parametrize("inn", ["0007542207", "004687496581", "00745222", "OO74390355"])
def test_invalid_inn_rejected(inn):
    assert not is_valid_inn(inn)
