import copy

from scripts.compare import Mismatch, compare
from tests.helpers import EMAILS, SITE_FORM, golden


def _site_form_card() -> dict:
    return copy.deepcopy(golden(SITE_FORM))


def test_every_golden_matches_itself():
    for path in EMAILS:
        assert compare(golden(path), golden(path)) == [], path.stem


def test_free_text_and_product_order_are_not_compared():
    card = _site_form_card()
    card["summary"] = "Другая формулировка"
    card["urgency"]["reason"] = "Другая причина"
    card["deadline"]["raw"] = "к 18.12"
    card["evidence"] = []
    card["products"][0]["raw_name"] = "макбуки"
    card["products"].reverse()
    card["company"]["name"] = 'ООО "студия  Пиксель"'
    assert compare(card, golden(SITE_FORM)) == []


def test_products_are_compared_by_sku_and_quantity():
    card = _site_form_card()
    card["products"][1]["quantity"] = 2
    card["needs_review"] = [{"field": "products.quantity", "reason": "количество под вопросом"}]
    assert compare(card, golden(SITE_FORM)) == [
        Mismatch("products", ["MON-DEL-P2425H × 2", "NB-APL-MBA13 × 4"], ["MON-DEL-P2425H × 4", "NB-APL-MBA13 × 4"]),
        Mismatch("needs_review", ["products.quantity"], []),
    ]


def test_missing_company_is_a_mismatch():
    card = _site_form_card()
    card["company"] = None
    card["request_type"] = "not_lead"
    assert compare(card, golden(SITE_FORM)) == [
        Mismatch("request_type", "not_lead", "order"),
        Mismatch("company.name", None, "ООО «Студия Пиксель»"),
    ]
