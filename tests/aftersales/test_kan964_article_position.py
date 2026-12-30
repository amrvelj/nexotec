"""KAN-964 PR-4: the article on the job — the article position (slice 2, section 3.3; criterion 1;
checks 103 to 106, 135 and 200; rulings 18, 69, 189, 192; decisions 103 to 107, 189; ADR-275 (1),
ADR-278 (1)).

- A new article line proposes the price in the order of decision 105 — the price set by hand,
  else the list price, else the purchase price plus the group's markup to the Rappen — and names
  its source; without any the advisor types (checks 103, 104).
- The proposal is kept as Parts keeps it: net or with VAT (P7), and the other figure follows from
  the one money calculation (check 105).
- A new price on the article changes no line (check 106).
- The line keeps the article's purchase price as its cost; «in the house» (ruling 192) is kept on
  the line, needs nothing ordered or arrived and does not stop «Rechnungsbereit» (check 200).
- The package lists the article lines with number, name, quantity, unit, price and cost; order and
  package total the same, to the Rappen (check 135).
- An article added to an accepted job is an addition (AS2-11's one function); the quantity follows
  the unit's rule (decision 189); the cost is shown only with «see purchase prices and cost».
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.service_order import ServiceOrderPosition
from app.aftersales.services.order_references import refresh_order_labels
from app.core.auth import AccessRole
from app.core.money import PriceEntry
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    headers,
    make_betrieb,
    new_order,
    set_setting,
)
from tests.response_text import without_ids_and_times

PRICES_ENTERED = "parts.prices_entered"


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    made = make_betrieb(client, db_session)
    set_setting(db_session, made.id, PRICES_ENTERED, "net")
    return made


def _ok(response, status: int | None = None) -> dict:
    assert response.status_code in ((status,) if status else (200, 201)), response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _boss(betrieb: Betrieb) -> dict[str, str]:
    return headers(betrieb, manager=True)


def _without_purchase_prices(client, betrieb: Betrieb) -> dict[str, str]:
    """A reader of Werkstatt without «see purchase prices»: no default role is one since Finanzen
    reads every figure (KAN-872, Anto 24.12.2026), so the auditor (who writes nothing) is stored
    «darf lesen, ohne Preise»."""

    _ok(client.put(f"/v1/dealerships/{betrieb.id}/read-access/auditor/workshop",
                   json={"mayRead": True, "withPrices": False}, headers=_boss(betrieb)))
    return headers(betrieb, AccessRole.AUDITOR)


def _parts(betrieb: Betrieb, path: str) -> str:
    return f"/v1/dealerships/{betrieb.id}/parts/{path}"


def _unit(client, betrieb: Betrieb, name: str, *, takes_decimals: bool = False) -> str:
    return _ok(client.post(_parts(betrieb, "units"), json={"name": name, "takesDecimals": takes_decimals},
                           headers=_boss(betrieb)), 201)["id"]


def _group(client, betrieb: Betrieb, name: str, markup: str | None = None) -> str:
    body: dict = {"name": name}
    if markup is not None:
        body["markupPercent"] = markup
    return _ok(client.post(_parts(betrieb, "article-groups"), json=body, headers=_boss(betrieb)), 201)["id"]


def _article(client, betrieb: Betrieb, *, unit: str, group: str, number: str = "WB-600", name: str = "Wischerblatt",
             entered: str = "net", **prices) -> dict:
    """An article with `prices` (purchasePrice, listPrice, manualPrice) at the order's location."""

    extra = {key: value for key, value in prices.items() if key in ("inHouse",)}
    price_row = {key: value for key, value in prices.items() if key not in extra}
    body: dict = {"number": number, "name": name, "articleGroupId": group, "unitId": unit, **extra}
    if price_row:
        body["prices"] = [{"locationId": str(betrieb.location_id), "entered": entered, **price_row}]
    return _ok(client.post(_parts(betrieb, "articles"), json=body, headers=_boss(betrieb)), 201)


def _set_prices(client, betrieb: Betrieb, article: dict, entered: str = "net", **prices) -> dict:
    return _ok(client.patch(
        _parts(betrieb, f"articles/{article['id']}"),
        json={"prices": [{"locationId": str(betrieb.location_id), "entered": entered, **prices}]},
        headers={**_boss(betrieb), "If-Match": str(article["version"])},
    ))


@pytest.fixture()
def piece(client, betrieb) -> str:
    return _unit(client, betrieb, "Stk")


@pytest.fixture()
def group(client, betrieb) -> str:
    return _group(client, betrieb, "Verschleissteile", markup="40")


def _job_order(client, db_session, betrieb) -> tuple[dict, str]:
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Wischer")
    return order, order["jobs"][0]["id"]


def _add_article(client, betrieb, order: dict, job_id: str, article: dict, quantity: str = "2", **body):
    return add_position(client, betrieb, order, job_id, kind="article", articleId=article["id"], quantity=quantity,
                        **body)


def _line(order: dict, job: int = 0) -> dict:
    (line,) = [p for p in order["jobs"][job]["positions"] if p["kind"] == "article"]
    return line


def _accept(client, betrieb, order: dict, *job_ids: str) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": j, "result": "accepted"} for j in job_ids]},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _arrive(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _billing(client, betrieb, order_id: str, request_headers=None) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order_id}/billing", headers=request_headers or headers(betrieb)))


def _ready(client, betrieb, order_id: str):
    version = _billing(client, betrieb, order_id)["version"]
    return client.post(f"/v1/service-orders/{order_id}/ready-for-billing", json={},
                       headers=headers(betrieb, if_match=version))


# --- checks 103 and 104: the proposal, in the order of decision 105, names its source -------------------


def test_check_103_a_new_line_proposes_the_price_by_hand_then_the_list_price_then_purchase_and_markup(
    client, db_session, betrieb, piece, group
):
    by_hand = _article(client, betrieb, unit=piece, group=group, number="A-1",
                       purchasePrice="10.00", listPrice="20.00", manualPrice="18.00")
    listed = _article(client, betrieb, unit=piece, group=group, number="A-2", purchasePrice="10.00", listPrice="20.00")
    bought = _article(client, betrieb, unit=piece, group=group, number="A-3", purchasePrice="10.00")
    order, job_id = _job_order(client, db_session, betrieb)

    for article, amount, source in ((by_hand, "18.0000", "manual"), (listed, "20.0000", "list"),
                                    (bought, "14.0000", "purchase_markup")):
        order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)
        (line,) = [p for p in order["jobs"][0]["positions"] if p["article"]["number"] == article["number"]]
        # The line names the source it took (ruling 18).
        assert (line["unitPrice"]["amount"], line["priceSource"]) == (amount, source)

    # The line dialog's search proposes the same, with the same sources.
    found = _ok(client.get(f"/v1/service-orders/{order['id']}/articles", params={"q": "A"}, headers=headers(betrieb)))
    assert [(a["number"], a["proposal"]["amount"], a["proposal"]["source"]) for a in found] == [
        ("A-1", "18.0000", "manual"), ("A-2", "20.0000", "list"), ("A-3", "14.00", "purchase_markup")]


def test_check_103_without_any_price_the_field_stays_empty_and_the_advisor_types(client, db_session, betrieb, piece):
    unpriced = _article(client, betrieb, unit=piece, group=_group(client, betrieb, "Ohne Aufschlag"), number="N-1")
    order, job_id = _job_order(client, db_session, betrieb)

    found = _ok(client.get(f"/v1/service-orders/{order['id']}/articles", params={"q": "N-1"}, headers=headers(betrieb)))
    assert [(a["number"], a["proposal"]) for a in found] == [("N-1", None)]
    refused = _add_article(client, betrieb, order, job_id, unpriced)
    assert (refused.status_code, _reason(refused)) == (409, "service_order_article_price_missing")

    order = _ok(_add_article(client, betrieb, order, job_id, unpriced, unitPrice="12.50", priceEntered="gross"), 201)
    line = _line(order)
    assert (line["unitPrice"]["amount"], line["unitPrice"]["entered"], line["priceSource"]) == (
        "12.5000", "gross", "typed")


def test_check_104_purchase_price_ten_and_a_markup_of_forty_percent_propose_fourteen(
    client, db_session, betrieb, piece, group
):
    article = _article(client, betrieb, unit=piece, group=group, purchasePrice="10.00")
    order, job_id = _job_order(client, db_session, betrieb)

    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)

    line = _line(order)
    # Decision 106: on the net purchase price, to the Rappen; the proposal is net.
    assert (line["unitPrice"]["amount"], line["unitPrice"]["entered"], line["priceSource"]) == (
        "14.0000", "net", "purchase_markup")


# --- check 105: net or with VAT, as the Betrieb keeps its prices (P7) ------------------------------------


@pytest.mark.parametrize(("basis", "net", "gross"), [("net", "100.0000", "108.1000"), ("gross", "92.5069", "100.0000")])
def test_check_105_a_list_price_of_one_hundred_is_net_or_gross_as_p7_keeps_it(
    client, db_session, betrieb, piece, group, basis, net, gross
):
    set_setting(db_session, betrieb.id, PRICES_ENTERED, basis)
    article = _article(client, betrieb, unit=piece, group=group, entered=basis, listPrice="100.00")
    order, job_id = _job_order(client, db_session, betrieb)

    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)

    price = _line(order)["unitPrice"]
    assert (price["amount"], price["entered"]) == ("100.0000", basis)
    # The other figure follows from the one money calculation at the Betrieb's 8.1 %.
    assert (price["net"], price["gross"]) == (net, gross)


# --- check 106: a new price on the article changes no line ------------------------------------------------


def test_check_106_a_new_price_on_the_article_changes_no_line_that_exists(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, purchasePrice="10.00", listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)

    _set_prices(client, betrieb, article, purchasePrice="11.00", listPrice="25.00")
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    line = _line(order)
    assert (line["unitPrice"]["amount"], line["lineNet"]) == ("20.0000", "40.00")
    assert (line["cost"]["unitCost"], line["cost"]["lineCost"]) == ("10.0000", "20.00")
    # A new line takes the new price (decision 107).
    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)
    newest = max(order["jobs"][0]["positions"], key=lambda p: p["sortIndex"])
    assert (newest["unitPrice"]["amount"], newest["cost"]["unitCost"]) == ("25.0000", "11.0000")


# --- check 200: «in the house» (ruling 192) ----------------------------------------------------------------


def test_check_200_an_in_house_line_carries_the_purchase_price_as_cost_and_does_not_stop_rechnungsbereit(
    client, db_session, betrieb, group
):
    litre = _unit(client, betrieb, "l", takes_decimals=True)
    oil = _article(client, betrieb, unit=litre, group=group, number="OEL-5W30", name="Motorenöl 5W-30",
                   purchasePrice="8.00", listPrice="24.00", inHouse=True)
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, oil, quantity="4.5"), 201)

    line = _line(order)
    assert (line["article"]["inHouse"], line["quantity"], line["article"]["unit"]) == (True, "4.500", "l")
    assert (line["cost"]["unitCost"], line["cost"]["lineCost"], line["cost"]["missing"]) == ("8.0000", "36.00", False)

    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))
    # Nothing ordered, nothing arrived: «Rechnungsbereit» is not stopped by the line.
    assert _billing(client, betrieb, order["id"])["stops"] == []
    _ok(_ready(client, betrieb, order["id"]), 201)
    (kept,) = _billing(client, betrieb, order["id"])["package"]["lines"]
    assert (kept["articleNumber"], kept["unitCost"], kept["cost"]) == ("OEL-5W30", "8.0000", "36.00")


def test_a_line_without_a_purchase_price_has_its_cost_missing_and_counts_zero(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)

    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)

    assert _line(order)["cost"] == {"unitCost": "0.0000", "lineCost": "0.00", "missing": True}


# --- check 135: the package lists the article lines; order and package total the same -----------------------


def test_check_135_the_package_lists_the_article_lines_and_order_and_package_total_the_same(
    client, db_session, betrieb, piece, group
):
    pads = _article(client, betrieb, unit=piece, group=group, number="BB-V-1182", name="Bremsbeläge vorne",
                    purchasePrice="31.15", listPrice="89.95", entered="net")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, pads, quantity="3", text="Bremsbeläge vorne (Satz)"), 201)
    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))

    _ok(_ready(client, betrieb, order["id"]), 201)

    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    package = _billing(client, betrieb, order["id"])["package"]
    (line,) = package["lines"]
    assert (line["kind"], line["articleId"], line["articleNumber"], line["articleName"]) == (
        "article", pads["id"], "BB-V-1182", "Bremsbeläge vorne")
    assert (line["text"], line["quantity"], line["unit"]) == ("Bremsbeläge vorne (Satz)", "3.000", "Stk")
    assert (line["unitPriceNet"], line["vatRate"], line["net"]) == ("89.9500", "8.10", "269.85")
    assert (line["unitCost"], line["cost"], line["costMissing"]) == ("31.1500", "93.45", False)
    (accepted,) = order["totals"]["accepted"]
    assert package["roundedTotal"] == accepted["roundedTotal"] == "291.70"
    assert package["net"] == accepted["net"]


# --- the quantity, the article, the right -------------------------------------------------------------------


def test_the_quantity_follows_the_articles_unit(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)

    for quantity, reason in (("1.5", "parts_quantity_not_whole"), ("0", "parts_quantity_not_above_zero")):
        refused = _add_article(client, betrieb, order, job_id, article, quantity=quantity)
        assert (refused.status_code, _reason(refused)) == (422, reason)
    missing = add_position(client, betrieb, order, job_id, kind="article", articleId=article["id"])
    assert (missing.status_code, _reason(missing)) == (422, "service_order_position_incomplete")

    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="2"), 201)
    line = _line(order)
    refused = client.patch(f"/v1/service-orders/{order['id']}/positions/{line['id']}", json={"quantity": "2.5"},
                           headers=headers(betrieb, if_match=order["version"]))
    assert (refused.status_code, _reason(refused)) == (422, "parts_quantity_not_whole")
    order = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{line['id']}", json={"quantity": "3"},
                             headers=headers(betrieb, if_match=order["version"])))
    assert (_line(order)["quantity"], _line(order)["lineNet"]) == ("3.000", "60.00")


def test_another_betriebs_or_an_inactive_article_is_refused(client, db_session, betrieb, piece, group):
    other = make_betrieb(client, db_session)
    set_setting(db_session, other.id, PRICES_ENTERED, "net")
    foreign = _article(client, other, unit=_unit(client, other, "Stk"), group=_group(client, other, "G"),
                       listPrice="5.00")
    gone = _article(client, betrieb, unit=piece, group=group, number="ALT-1", listPrice="5.00")
    _ok(client.patch(_parts(betrieb, f"articles/{gone['id']}"), json={"isActive": False},
                     headers={**_boss(betrieb), "If-Match": str(gone["version"])}))
    order, job_id = _job_order(client, db_session, betrieb)

    refused = _add_article(client, betrieb, order, job_id, foreign)
    assert (refused.status_code, _reason(refused)) == (422, "service_order_article_unknown")
    refused = _add_article(client, betrieb, order, job_id, gone)
    assert (refused.status_code, _reason(refused)) == (409, "service_order_article_inactive")
    # The search offers no inactive article.
    assert _ok(client.get(f"/v1/service-orders/{order['id']}/articles", params={"q": "ALT"},
                          headers=headers(betrieb))) == []


def test_check_153_without_see_purchase_prices_the_order_shows_no_cost_and_no_price_from_the_purchase_price(
    client, db_session, betrieb, piece, group
):
    article = _article(client, betrieb, unit=piece, group=group, purchasePrice="10.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)
    reader = _without_purchase_prices(client, betrieb)

    read = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=reader))
    assert _line(read)["cost"] is None and _line(order)["cost"] is not None
    found = _ok(client.get(f"/v1/service-orders/{order['id']}/articles", params={"q": "WB"}, headers=reader))
    assert [(a["proposal"], a["purchasePrice"]) for a in found] == [(None, None)]
    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))
    _ok(_ready(client, betrieb, order["id"]), 201)
    (line,) = _billing(client, betrieb, order["id"], request_headers=reader)["package"]["lines"]
    assert (line["unitCost"], line["cost"], line["costMissing"]) == (None, None, None)


# --- the addition (AS2-11's one function) and the answer's lines --------------------------------------------


def test_an_article_added_to_an_accepted_job_goes_onto_its_addition(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)
    order = _accept(client, betrieb, order, job_id)

    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)

    (addition,) = [job for job in order["jobs"] if job["additionOfJobId"] == job_id]
    assert (addition["additionNumber"], addition["answerState"]) == (1, "waiting")
    assert [p["quantity"] for p in addition["positions"]] == ["1.000"]
    # A higher quantity on the accepted line is asked as a whole (D4 follow-up A).
    line = next(p for p in order["jobs"] if p["id"] == job_id)["positions"][0]
    order = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{line['id']}", json={"quantity": "5"},
                             headers=headers(betrieb, if_match=order["version"])))
    accepted = next(job for job in order["jobs"] if job["id"] == job_id)
    assert (accepted["answerState"], accepted["positions"][0]["quantity"]) == ("accepted", "2.000")
    copy = next(p for p in addition["positions"] + [
        p for job in order["jobs"] if job["additionOfJobId"] == job_id for p in job["positions"]]
        if p.get("replacesPositionId") == line["id"])
    assert (copy["quantity"], copy["article"]["articleId"]) == ("5.000", article["id"])


def test_the_answer_keeps_the_article_line(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)

    order = _accept(client, betrieb, order, job_id)

    (kept,) = order["jobs"][0]["answers"][0]["lines"]
    assert (kept["kind"], kept["articleId"], kept["articleNumber"], kept["quantity"], kept["unit"]) == (
        "article", article["id"], "WB-600", "2.000", "Stk")
    assert kept["lineNet"] == "40.00"


def test_an_open_orders_article_line_takes_the_articles_new_name_overnight(client, db_session, betrieb, piece, group):
    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)
    _ok(client.patch(_parts(betrieb, f"articles/{article['id']}"), json={"name": "Wischerblatt 600 mm"},
                     headers={**_boss(betrieb), "If-Match": str(article["version"])}))

    report = refresh_order_labels(db_session)

    db_session.expire_all()
    row = db_session.scalars(select(ServiceOrderPosition).where(
        ServiceOrderPosition.id == uuid.UUID(_line(order)["id"]))).one()
    assert (row.article_label, row.article_number) == ("Wischerblatt 600 mm", "WB-600")
    assert any(changed[0] == row.id for changed in report.positions_changed)
    assert row.price_entered is PriceEntry.NET


def test_check_153_the_betriebs_read_setting_with_prices_shows_the_cost_and_without_hides_it(
    client, db_session, betrieb, piece, group
):
    """KAN-872 meets KAN-964: an article line's cost follows the Betrieb's read setting, as Parts'
    own purchase-price check does — Werkstatt «mit Preisen» opens it to a role the matrix keeps it from."""

    article = _article(client, betrieb, unit=piece, group=group, purchasePrice="10.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)
    reader = headers(betrieb, AccessRole.AUDITOR)

    def cost_seen(with_prices: bool):
        _ok(client.put(f"/v1/dealerships/{betrieb.id}/read-access/auditor/workshop",
                       json={"mayRead": True, "withPrices": with_prices}, headers=_boss(betrieb)))
        return _line(_ok(client.get(f"/v1/service-orders/{order['id']}", headers=reader)))["cost"]

    assert cost_seen(False) is None
    assert cost_seen(True) == {"unitCost": "10.0000", "lineCost": "20.00", "missing": False}
    # Finanzen reads Werkstatt with prices whatever is stored (KAN-872, Anto 24.12.2026).
    finance = headers(betrieb, AccessRole.FINANCE)
    assert _line(_ok(client.get(f"/v1/service-orders/{order['id']}", headers=finance)))["cost"] is not None


def test_check_153_the_orders_history_shows_no_cost_without_see_purchase_prices(client, db_session, betrieb, piece, group):
    """The review of 2026-12-11: the history row of an article line keeps its cost (the audit log keeps
    what happened); `GET …/history` leaves it out for a reader without «see purchase prices»."""

    article = _article(client, betrieb, unit=piece, group=group, purchasePrice="10.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article), 201)

    def cost_keys(request_headers) -> set[str]:
        found: set[str] = set()

        def walk(value):
            if isinstance(value, dict):
                found.update(k for k in value if k in {"unitCost", "cost", "lineCost", "costMissing"})
                for inner in value.values():
                    walk(inner)
            elif isinstance(value, list):
                for inner in value:
                    walk(inner)

        walk(_ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=request_headers))["items"])
        return found

    assert "unitCost" in cost_keys(_boss(betrieb))
    assert cost_keys(_without_purchase_prices(client, betrieb)) == set()


def test_check_152_the_technician_reads_neither_the_order_nor_its_article_search(
    client, db_session, betrieb, piece, group
):
    """KAN-964 PR-5 (check 152): D13's search and D17's lines come from the order's reads, which the
    technician is refused — so no screen of this PR shows him a price or a cost."""

    article = _article(client, betrieb, unit=piece, group=group, listPrice="20.00", purchasePrice="8.00")
    order, job_id = _job_order(client, db_session, betrieb)
    order = _ok(_add_article(client, betrieb, order, job_id, article, quantity="1"), 201)
    technician = headers(betrieb, AccessRole.TECHNICIAN)
    for path in (f"/v1/service-orders/{order['id']}", f"/v1/service-orders/{order['id']}/articles?q=wisch"):
        response = client.get(path, headers=technician)
        assert response.status_code == 403, (path, response.text)
        said = without_ids_and_times(response.text)  # a timestamp may hold «20.00» (KAN-1836)
        assert "20.00" not in said and "8.00" not in said
