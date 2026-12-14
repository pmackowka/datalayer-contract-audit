"""Kontrakt e-commerce na stronie-atrapie sklepu: bez sieci, więc wchodzi do `make check`.

Przepływ:

    atrapa sklepu z tego pliku (domena .test)
    ┌ → klik „Kup” i push         ◀ TU JESTEŚ: wejście do test_ecommerce.py
    │ → capture.py                podsłuch przenosi null i listę produktów
    └ → validate_ecommerce_push() kontrakt z contract.py
"""

import copy
import json
from typing import Any

import pytest
from playwright.sync_api import Page, Route
from pydantic import ValidationError

from datalayer_audit.capture import DataLayerSpy
from datalayer_audit.contract import (
    ClearEcommerce,
    Purchase,
    ecommerce_sequence_errors,
    validate_ecommerce_push,
)

URL = "https://shop.test/"

PURCHASE: dict[str, Any] = {
    "event": "purchase",
    "ecommerce": {
        "transaction_id": "T-1001",
        "value": 70,
        "currency": "PLN",
        "shipping": 12.99,
        "items": [
            {"item_id": "SKU-1", "item_name": "Kubek", "price": 19.99, "quantity": 3},
            {"item_id": "SKU-2", "item_name": "Notes", "price": 10.03, "quantity": 1},
        ],
    },
}

SHOP = """<html><body><button id="buy">Kup</button><script>
  window.dataLayer = window.dataLayer || [];
  document.getElementById('buy').addEventListener('click', () => {
    dataLayer.push({ecommerce: null});
    dataLayer.push(%s);
  });
</script></body></html>"""


def serve_shop(page: Page) -> None:
    def handler(route: Route) -> None:
        route.fulfill(content_type="text/html", body=SHOP % json.dumps(PURCHASE))

    page.route(URL, handler)
    page.goto(URL)


def test_shop_purchase_passes_the_contract(page: Page, datalayer: DataLayerSpy) -> None:
    serve_shop(page)
    page.click("#buy")

    payloads = [p.payload for p in datalayer.pushes()]
    assert payloads == [{"ecommerce": None}, PURCHASE]
    assert [type(validate_ecommerce_push(p)) for p in payloads] == [ClearEcommerce, Purchase]


def test_purchase_repeated_after_reload_is_reported(page: Page, datalayer: DataLayerSpy) -> None:
    serve_shop(page)
    page.click("#buy")
    first = [p.payload for p in datalayer.pushes()]
    assert ecommerce_sequence_errors(first) == []

    page.reload()
    page.click("#buy")
    both = first + [p.payload for p in datalayer.pushes()]
    assert ecommerce_sequence_errors(both) == ["push #3: ten sam transaction_id co push #1"]


def test_purchase_without_transaction_id_is_not_counted_as_duplicate() -> None:
    push = {"event": "purchase", "ecommerce": {}}
    clear = {"ecommerce": None}
    assert ecommerce_sequence_errors([clear, push, clear, push]) == []


@pytest.mark.parametrize(
    "payloads",
    [[PURCHASE], [{"ecommerce": None}, {"event": "gtm.js"}, PURCHASE]],
    ids=["no_clear", "push_between_clear_and_purchase"],
)
def test_purchase_without_clear_right_before_is_reported(payloads: list[Any]) -> None:
    errors = ecommerce_sequence_errors(payloads)
    assert len(errors) == 1
    assert "bez {ecommerce: null}" in errors[0]


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("value",), 82.99, "suma price \\* quantity=70.00"),
        (("currency",), "zł", "String should match pattern"),
        (("transaction_id",), "", "at least 1 character"),
        (("items",), [], "at least 1 item"),
        (("coupon",), "jan@example.com", "adres e-mail"),
        (("items", 0, "item_name"), "Grawer anna.n@example.com", "adres e-mail"),
        (("items", 0, "quantity"), "3", "valid integer"),
        (("items", 0, "margin"), 0.4, "Extra inputs"),
        (("value",), 70.01, "suma price"),
        (("items", 0, "price"), -1.0, "greater than or equal to 0"),
        (("items", 0, "quantity"), 0, "greater than 0"),
        (("tax",), float("nan"), "finite number"),
        (("items", 0, "item_name"), "[undefined]", "undefined zamiast tekstu"),
        (("transaction_id",), "jan%40example.com", "adres e-mail"),
        (("items", 0, "item_brand"), "jan@example.com", "adres e-mail"),
    ],
    ids=[
        "value_with_shipping",
        "currency_symbol",
        "empty_transaction_id",
        "no_items",
        "email_in_coupon",
        "email_in_item_name",
        "quantity_as_text",
        "unplanned_item_field",
        "value_off_by_one_grosz",
        "negative_price",
        "zero_quantity",
        "nan_tax",
        "undefined_item_name",
        "encoded_email_as_id",
        "email_in_item_brand",
    ],
)
def test_broken_purchase_is_rejected(
    path: tuple[str | int, ...], value: object, message: str
) -> None:
    push = copy.deepcopy(PURCHASE)
    target: Any = push["ecommerce"]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError, match=message) as excinfo:
        validate_ecommerce_push(push)
    assert "example.com" not in str(excinfo.value)


def test_float_rounding_does_not_reject_a_correct_value() -> None:
    push = copy.deepcopy(PURCHASE)
    push["ecommerce"]["items"] = [{"item_id": "A", "item_name": "A", "price": 0.1, "quantity": 3}]
    push["ecommerce"]["value"] = 0.3
    validate_ecommerce_push(push)


@pytest.mark.parametrize("push", [{}, {"ecommerce": {}}, {"event": "refund"}])
def test_other_shapes_are_rejected(push: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        validate_ecommerce_push(push)
