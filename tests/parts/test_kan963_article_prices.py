"""KAN-963: an article's prices (slice 2, section 3.1; ADR-261 (2), (3)) — prices per location,
append-only (decision 107; check 106 at the rule), the one rule for a price field, net or with
VAT (P7, ruling 189), the sales price a new line proposes (ruling 69; checks 103 and 104 at
the rule), «list price old» (decision 122, P3), and who sees a purchase price (section 3.19,
ruling 198; check 153)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core import permissions
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.money import PriceEntry
from app.parts.models.article_location import ArticlePrice, PartsLocation, PriceKind
from app.parts.models.master_data import ArticleGroup
from app.parts.services import article_prices, articles
from app.platform.organisation.models.dealership import Dealership
from tests import parts_support as p
from tests.identity_support import create_dealership
from tests.parts import article_support as a
from tests.token_support import dealer_group_of


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    shop = a.make_shop(client, db_session)
    a.setting(db_session, shop, "parts.prices_entered", "gross")
    return shop


@pytest.fixture()
def seat(db_session, shop) -> str:
    return a.seat(db_session, shop)


def _prices(seat: str, **prices) -> dict:
    return {"prices": [{"locationId": seat, **prices}]}


def _rows(db_session, article_id) -> list[tuple[str, int, Decimal | None, str | None]]:
    db_session.expire_all()
    return [
        (row.kind.value, row.sequence, row.amount, row.entered.value if row.entered else None)
        for row in db_session.scalars(
            select(ArticlePrice)
            .where(ArticlePrice.article_id == uuid.UUID(str(article_id)))
            .order_by(ArticlePrice.kind, ArticlePrice.sequence)
        )
    ]


def _at(article: dict, location_id: str) -> dict:
    (location,) = [item for item in article["locations"] if item["locationId"] == location_id]
    return location


# --- prices per location ------------------------------------------------------------------------


def test_an_article_without_prices_has_no_location_and_parts_no_row_for_one(client, db_session, shop):
    article = a.create(client, shop)

    assert article["locations"] == []
    assert article["isListPriceOld"] is False
    assert db_session.scalars(select(PartsLocation)).all() == []


def test_a_new_article_takes_its_prices_with_it(client, db_session, shop, seat):
    article = a.create(
        client, shop, **_prices(seat, entered="gross", purchasePrice="11.2", listPrice="24.5")
    )

    location = _at(article, seat)
    assert location["locationName"] == a.seat_name(db_session, shop)
    assert location["shelf"] is None
    assert location["purchase"]["price"]["amount"] == "11.2000"
    assert location["purchase"]["price"]["entered"] is None
    assert location["listPrice"]["amount"] == "24.5000"
    assert location["listPrice"]["entered"] == "gross"
    assert location["manualPrice"] is None
    assert location["listPriceOld"] is False
    assert _rows(db_session, article["id"]) == [
        ("list", 1, Decimal("24.5000"), "gross"),
        ("purchase", 1, Decimal("11.2000"), None),
    ]
    # One row of Parts' own for the location, with its name beside the id.
    (row,) = db_session.scalars(select(PartsLocation)).all()
    assert (str(row.location_id), row.location_label) == (seat, location["locationName"])


def test_a_price_carries_when_and_by_whom(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, purchasePrice="11.20"))

    price = _at(article, seat)["purchase"]["price"]
    (row,) = db_session.scalars(select(ArticlePrice)).all()
    assert price["byName"] == row.created_by_name
    assert row.created_by_name and row.created_by is not None
    assert dt.datetime.fromisoformat(price["since"]) == row.created_at


def test_a_new_price_is_a_new_row_and_no_row_that_exists_changes(client, db_session, shop, seat):
    """Check 106 at the rule: «a new price on the article changes no line that exists» — the
    article's own rows are the first such lines."""

    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="10", listPrice="20"))
    first = {row.id: (row.amount, row.created_at) for row in db_session.scalars(select(ArticlePrice))}

    changed = a.change(client, shop, article, _prices(seat, entered="gross", listPrice="22.50"))

    assert changed["version"] == article["version"] + 1
    assert _at(changed, seat)["listPrice"]["amount"] == "22.5000"
    assert _at(changed, seat)["purchase"]["price"]["amount"] == "10.0000"
    assert _rows(db_session, article["id"]) == [
        ("list", 1, Decimal("20.0000"), "gross"),
        ("list", 2, Decimal("22.5000"), "gross"),
        ("purchase", 1, Decimal("10.0000"), None),
    ]
    db_session.expire_all()
    still = {row.id: (row.amount, row.created_at) for row in db_session.scalars(select(ArticlePrice)) if row.id in first}
    assert still == first


def test_a_price_typed_again_as_it_stands_writes_nothing(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="10", listPrice="20"))

    same = a.change(client, shop, article, _prices(seat, entered="gross", purchasePrice="10.00", listPrice="20.0"))

    assert same == article
    assert len(_rows(db_session, article["id"])) == 2


def test_a_price_named_with_nothing_is_taken_away_and_nothing_is_taken_from_nothing(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, entered="gross", listPrice="20", manualPrice="19"))

    without = a.change(client, shop, article, _prices(seat, manualPrice=None, purchasePrice=None))

    assert _at(without, seat)["manualPrice"] is None
    assert _at(without, seat)["listPrice"]["amount"] == "20.0000"
    assert _rows(db_session, article["id"]) == [
        ("list", 1, Decimal("20.0000"), "gross"),
        ("manual", 1, Decimal("19.0000"), "gross"),
        ("manual", 2, None, None),
    ]
    # Taken away again: nothing more to say.
    assert a.change(client, shop, without, _prices(seat, manualPrice=None)) == without


def test_a_price_not_named_is_left_as_it_is(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="10", listPrice="20"))

    renamed = a.change(client, shop, article, {"name": "Bremsbeläge vorne"})

    assert renamed["locations"] == article["locations"]
    assert len(_rows(db_session, article["id"])) == 2


def test_each_location_has_its_own_prices(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    article = a.create(
        client,
        shop,
        prices=[{"locationId": seat, "purchasePrice": "10"}, {"locationId": north, "purchasePrice": "12"}],
    )

    assert {item["locationId"]: item["purchase"]["price"]["amount"] for item in article["locations"]} == {
        seat: "10.0000",
        north: "12.0000",
    }
    changed = a.change(client, shop, article, _prices(north, purchasePrice="13"))
    assert _at(changed, seat)["purchase"]["price"]["amount"] == "10.0000"
    assert _at(changed, north)["purchase"]["price"]["amount"] == "13.0000"


def test_a_location_is_one_of_this_betriebs_and_named_once(client, db_session, shop, seat):
    other = uuid.UUID(create_dealership(client))
    foreign = str(a.seat_of(db_session, other))

    for location_id in (foreign, str(uuid.uuid4())):
        refusal = a.create(client, shop, status=422, **_prices(location_id, purchasePrice="10"))
        assert refusal["error"]["details"] == {
            "reason": "unknown_location",
            "field": "prices.0.locationId",
            "locationId": location_id,
        }
    twice = a.create(
        client,
        shop,
        status=422,
        prices=[{"locationId": seat, "purchasePrice": "10"}, {"locationId": seat, "listPrice": "20", "entered": "gross"}],
    )
    assert twice["error"]["details"] == {"reason": "parts_location_twice", "field": "prices.1.locationId"}
    assert db_session.scalars(select(PartsLocation)).all() == []


# --- one rule for every field -------------------------------------------------------------------


@pytest.mark.parametrize(
    "price, reason",
    [("-0.01", "parts_price_below_zero"), ("1.23456", "parts_price_too_precise")],
)
def test_a_price_that_cannot_be_meant_is_refused_with_its_field(client, shop, seat, price, reason):
    refusal = a.create(client, shop, status=422, **_prices(seat, purchasePrice=price))

    # More than four decimals is the schema's refusal or the rule's: both are a 422.
    details = refusal["error"].get("details") or {}
    if "reason" in details:
        assert (details["reason"], details["field"]) == (reason, "prices.0.purchasePrice")


def test_zero_is_a_price(client, shop, seat):
    article = a.create(client, shop, **_prices(seat, purchasePrice="0"))

    assert _at(article, seat)["purchase"]["price"]["amount"] == "0.0000"


# --- net or with VAT (P7, ruling 189) ------------------------------------------------------------


def test_a_list_price_keeps_how_it_was_typed_and_a_later_switch_changes_no_price(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, entered="gross", listPrice="24.50"))

    a.setting(db_session, shop, "parts.prices_entered", "net")

    assert _at(a.read(client, shop, article), seat)["listPrice"] == _at(article, seat)["listPrice"]
    # The same figure typed under the new switch is another price.
    typed_net = a.change(client, shop, article, _prices(seat, entered="net", listPrice="24.50"))
    assert _at(typed_net, seat)["listPrice"]["entered"] == "net"
    assert [row[3] for row in _rows(db_session, article["id"])] == ["gross", "net"]


def _vat(db_session, shop, rate: str | None) -> None:
    db_session.execute(
        update(Dealership).where(Dealership.id == shop.dealership_id).values(vat_rate=Decimal(rate) if rate else None)
    )
    db_session.commit()


def test_a_price_typed_on_the_other_side_is_kept_on_p7s_side_worked_out_to_the_rappen(client, db_session, shop, seat):
    """KAN-1268 (Anto, 2026-12-21, «A»): either side may be typed; the row keeps P7's side, the
    other worked out exactly with the Betrieb's rate and rounded once to the Rappen, half up."""

    _vat(db_session, shop, "8.1")
    article = a.create(client, shop)

    # P7 «inkl. MWST»: CHF 19.00 typed net is 20.539 with VAT, kept as 20.54.
    changed = a.change(client, shop, article, _prices(seat, entered="net", manualPrice="19"))
    assert _at(changed, seat)["manualPrice"]["entered"] == "gross"
    assert _rows(db_session, article["id"]) == [("manual", 1, Decimal("20.5400"), "gross")]

    # Each price says its own side: the list price typed with VAT stays as typed, to four places.
    both = a.change(
        client,
        shop,
        changed,
        _prices(seat, listPriceEntered="gross", listPrice="30.1234", manualPriceEntered="net", manualPrice="10"),
    )
    assert _rows(db_session, both["id"]) == [
        ("list", 1, Decimal("30.1234"), "gross"),
        ("manual", 1, Decimal("20.5400"), "gross"),
        ("manual", 2, Decimal("10.8100"), "gross"),
    ]

    # P7 «netto»: CHF 10.00 typed with VAT is 9.2506… net, kept as 9.25.
    a.setting(db_session, shop, "parts.prices_entered", "net")
    net = a.change(client, shop, both, _prices(seat, entered="gross", listPrice="10"))
    assert _at(net, seat)["listPrice"] == {**_at(net, seat)["listPrice"], "amount": "9.2500", "entered": "net"}


def test_the_other_side_without_a_vat_rate_is_refused_and_a_price_without_a_side_too(client, db_session, shop, seat):
    _vat(db_session, shop, None)
    article = a.create(client, shop)

    refusal = a.change(client, shop, article, _prices(seat, entered="net", manualPrice="19"), status=409)
    assert refusal["error"]["details"] == {"reason": "parts_vat_rate_not_set", "field": "prices.0.manualPrice"}
    # Typed on P7's own side, no rate is needed.
    a.change(client, shop, article, _prices(seat, entered="gross", manualPrice="19"))
    unsaid = a.change(client, shop, a.read(client, shop, article), _prices(seat, listPrice="19"), status=422)
    assert unsaid["error"]["details"] == {"reason": "parts_price_entry_basis_required", "field": "prices.0.listPrice"}
    assert _rows(db_session, article["id"]) == [("manual", 1, Decimal("19.0000"), "gross")]


def test_a_figure_worked_out_above_the_price_limit_is_refused_as_too_large(client, db_session, shop, seat):
    """KAN-1268 review finding 4: the kept figure obeys the one rule for a price, so a net figure
    whose gross no column holds is a 422 naming the field, never a database error."""

    _vat(db_session, shop, "8.1")
    article = a.create(client, shop)

    refusal = a.change(client, shop, article, _prices(seat, entered="net", listPrice="99999999"), status=422)

    assert refusal["error"]["details"]["reason"] == "parts_price_too_large"
    assert refusal["error"]["details"]["field"] == "prices.0.listPrice"
    assert _rows(db_session, article["id"]) == []


def test_without_p7_prices_are_kept_with_vat(client, db_session, seat, shop):
    """KAN-1268 (ADR-380 (11)): P7 not set acts as «inkl. MWST», the one preset of Parts."""

    a.setting(db_session, shop, "parts.prices_entered", None)
    article = a.create(client, shop, **_prices(seat, purchasePrice="10"))

    changed = a.change(client, shop, article, _prices(seat, entered="gross", listPrice="20"))

    assert _at(changed, seat)["listPrice"]["entered"] == "gross"
    assert _rows(db_session, article["id"]) == [("list", 1, Decimal("20.0000"), "gross"), ("purchase", 1, Decimal("10.0000"), None)]


def test_a_location_with_its_own_switch_keeps_its_prices_its_own_way(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    a.setting(db_session, shop, "parts.prices_entered", "net", location_id=north)

    article = a.create(
        client,
        shop,
        prices=[
            {"locationId": seat, "entered": "gross", "listPrice": "24.50"},
            {"locationId": north, "entered": "net", "listPrice": "22.70"},
        ],
    )

    assert {item["locationId"]: item["listPrice"]["entered"] for item in article["locations"]} == {
        seat: "gross",
        north: "net",
    }


# --- the sales price a new line proposes (ruling 69; checks 103, 104) ---------------------------


def _markup(db_session, shop, percent: str | None) -> None:
    db_session.execute(
        update(ArticleGroup)
        .where(ArticleGroup.id == uuid.UUID(shop.group))
        .values(markup_percent=Decimal(percent) if percent is not None else None)
    )
    db_session.commit()


def test_the_proposal_is_the_price_by_hand_else_the_list_price_else_purchase_plus_markup(client, db_session, shop, seat):
    _markup(db_session, shop, "40")
    article = a.create(client, shop)
    assert article["locations"] == []

    bought = a.change(client, shop, article, _prices(seat, purchasePrice="10.00"))
    # Check 104: CHF 10.00 and a markup of 40 % propose CHF 14.00.
    proposal = _at(bought, seat)["salesPrice"]
    assert (proposal["amount"], proposal["source"], proposal["entered"]) == ("14.00", "purchase_markup", "net")
    assert proposal["since"] == _at(bought, seat)["purchase"]["price"]["since"]

    listed = a.change(client, shop, bought, _prices(seat, entered="gross", listPrice="24.50"))
    proposal = _at(listed, seat)["salesPrice"]
    assert (proposal["amount"], proposal["source"], proposal["entered"]) == ("24.5000", "list", "gross")

    by_hand = a.change(client, shop, listed, _prices(seat, entered="gross", manualPrice="19.90"))
    proposal = _at(by_hand, seat)["salesPrice"]
    assert (proposal["amount"], proposal["source"], proposal["entered"]) == ("19.9000", "manual", "gross")

    # Taken away, the next in the order leads again.
    back = a.change(client, shop, by_hand, _prices(seat, manualPrice=None))
    assert _at(back, seat)["salesPrice"]["source"] == "list"


def test_without_a_markup_or_without_any_price_nothing_is_proposed(client, db_session, shop, seat):
    _markup(db_session, shop, None)

    article = a.create(client, shop, **_prices(seat, purchasePrice="10.00"))

    assert _at(article, seat)["salesPrice"] is None
    # A markup of nothing is a markup: the purchase price is the proposal.
    _markup(db_session, shop, "0")
    assert _at(a.read(client, shop, article), seat)["salesPrice"]["amount"] == "10.00"


@pytest.mark.parametrize(
    "purchase, markup, proposed",
    [
        ("10.00", "40", "14.00"),
        ("11.2", "35", "15.12"),
        ("0.335", "0", "0.34"),  # half a Rappen goes up
        ("0.3349", "0", "0.33"),
        ("3.33", "33.33", "4.44"),  # 4.439889
        ("0", "40", "0.00"),
    ],
)
def test_purchase_plus_markup_is_rounded_to_the_rappen(purchase, markup, proposed):
    """Decision 106, at the rule."""

    row = ArticlePrice(kind=PriceKind.PURCHASE, sequence=1, amount=Decimal(purchase), created_at=dt.datetime.now(dt.UTC))

    proposal = article_prices.propose_sales_price(
        manual=None, list_price=None, purchase=row, markup_percent=Decimal(markup)
    )

    assert proposal is not None
    assert (str(proposal.amount), proposal.source, proposal.entered) == (
        proposed,
        article_prices.PriceSource.PURCHASE_MARKUP,
        PriceEntry.NET,
    )


# --- «list price old» (decision 122; P3) ---------------------------------------------------------


def _age(db_session, article_id, kind: str, days: int) -> None:
    """Move a price row's date back. The table is append-only for the product; a test has no
    other way to make a price old."""

    db_session.execute(
        update(ArticlePrice)
        .where(ArticlePrice.article_id == uuid.UUID(str(article_id)), ArticlePrice.kind == PriceKind(kind))
        .values(created_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=days))
    )
    db_session.commit()


def test_a_list_price_older_than_the_months_the_betrieb_sets_is_marked_old(client, db_session, shop, seat):
    old = a.create(client, shop, "GL-H7-55W", "Glühlampe H7 55 W", **_prices(seat, entered="gross", listPrice="4.90"))
    fresh = a.create(client, shop, "FI-OEL-2241", "Ölfilter", **_prices(seat, entered="gross", listPrice="12.00"))
    _age(db_session, old["id"], "list", 200)

    # No P3: no list price is old.
    assert a.read(client, shop, old)["isListPriceOld"] is False
    assert a.found(client, shop, chip="list_price_old") == []

    a.setting(db_session, shop, "parts.list_price_old_months", 6, location_id=seat)

    marked = a.read(client, shop, old)
    assert marked["isListPriceOld"] is True
    assert _at(marked, seat)["listPriceOld"] is True
    assert a.read(client, shop, fresh)["isListPriceOld"] is False
    assert a.found(client, shop, chip="list_price_old") == ["GL-H7-55W"]
    assert {item["number"]: item["isListPriceOld"] for item in a.page(client, shop)} == {
        "GL-H7-55W": True,
        "FI-OEL-2241": False,
    }

    # A new list price is new again; one taken away is not old.
    again = a.change(client, shop, marked, _prices(seat, entered="gross", listPrice="5.20"))
    assert again["isListPriceOld"] is False
    assert a.found(client, shop, chip="list_price_old") == []


def test_only_the_list_price_in_force_counts_and_only_the_list_price(client, db_session, shop, seat):
    a.setting(db_session, shop, "parts.list_price_old_months", 6, location_id=seat)
    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="3", listPrice="4.90", manualPrice="5"))
    _age(db_session, article["id"], "purchase", 400)
    _age(db_session, article["id"], "manual", 400)

    assert a.read(client, shop, article)["isListPriceOld"] is False

    _age(db_session, article["id"], "list", 400)
    assert a.read(client, shop, article)["isListPriceOld"] is True
    gone = a.change(client, shop, a.read(client, shop, article), _prices(seat, listPrice=None))
    assert gone["isListPriceOld"] is False
    assert a.found(client, shop, chip="list_price_old") == []


def test_old_is_older_than_the_day_that_many_months_back():
    cutoff = article_prices._months_before

    assert cutoff(dt.date(2026, 12, 5), 6) == dt.date(2026, 6, 5)
    assert cutoff(dt.date(2026, 3, 31), 1) == dt.date(2026, 2, 28)
    assert cutoff(dt.date(2028, 3, 31), 1) == dt.date(2028, 2, 29)
    assert cutoff(dt.date(2026, 1, 15), 13) == dt.date(2024, 12, 15)
    assert cutoff(dt.date(2026, 12, 5), 120) == dt.date(2016, 12, 5)


def test_a_list_price_is_old_from_the_day_after_and_each_location_counts_its_own_months(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    a.setting(db_session, shop, "parts.list_price_old_months", 6, location_id=seat)
    a.create(
        client,
        shop,
        prices=[
            {"locationId": seat, "entered": "gross", "listPrice": "4.90"},
            {"locationId": north, "entered": "gross", "listPrice": "4.90"},
        ],
    )
    entered = dt.datetime(2026, 6, 5, 10, 0, tzinfo=dt.UTC)
    db_session.execute(update(ArticlePrice).values(created_at=entered))
    db_session.commit()
    row = db_session.scalars(select(articles.Article)).one()

    def old_at(now: dt.datetime) -> dict[str, bool]:
        view = articles.view(db_session, row, now=now)
        return {str(location.location_id): location.list_price_old for location in view.locations}

    # Six months to the day: six months old, not older.
    assert old_at(dt.datetime(2026, 12, 5, 12, 0, tzinfo=dt.UTC)) == {seat: False, north: False}
    assert old_at(dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.UTC)) == {seat: True, north: False}
    a.setting(db_session, shop, "parts.list_price_old_months", 3, location_id=north)
    assert old_at(dt.datetime(2026, 12, 5, 12, 0, tzinfo=dt.UTC)) == {seat: False, north: True}


# --- who sees a purchase price (section 3.19; ruling 198; checks 152, 153) -----------------------


@pytest.mark.parametrize("roles", [{AccessRole.AFTERSALES}, {AccessRole.PARTS}, {AccessRole.AUDITOR}])
def test_the_desk_the_parts_store_and_the_auditor_see_the_purchase_price(client, db_session, shop, seat, roles):
    article = a.create(client, shop, **_prices(seat, purchasePrice="11.20"))
    reader = p.headers(client, db_session, shop.dealership_id, roles=frozenset(roles))

    assert _at(a.read(client, shop, article, headers=reader), seat)["purchase"] == _at(article, seat)["purchase"]


def test_a_reader_without_the_right_gets_no_purchase_price_and_the_rest(client, db_session, shop, seat, monkeypatch):
    """Check 153. Today everyone who reads articles holds «see purchase prices and cost»
    (ruling 198), so the test takes the right from the desk — as KAN-872 may one day."""

    _markup(db_session, shop, "40")
    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="11.20", listPrice="24.50"))
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))
    row = permissions.CAPABILITY_MATRIX["parts_purchase_prices"]
    monkeypatch.setitem(
        permissions.CAPABILITY_MATRIX,
        "parts_purchase_prices",
        permissions.Capability(read_roles=row.read_roles - {AccessRole.AFTERSALES}, write_roles=row.write_roles),
    )

    seen = a.read(client, shop, article, headers=desk)

    location = _at(seen, seat)
    assert location["purchase"] is None
    assert "11.2" not in str(seen)
    assert location["listPrice"]["amount"] == "24.5000"
    assert location["salesPrice"]["source"] == "list"
    # The manager still sees it.
    assert _at(a.read(client, shop, article), seat)["purchase"]["price"]["amount"] == "11.2000"


def test_the_technician_reads_no_price_at_all(client, db_session, shop, seat):
    """Check 152 for these screens: the technician is on no row of Parts."""

    article = a.create(client, shop, **_prices(seat, purchasePrice="11.20"))
    technician = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.TECHNICIAN}))

    assert client.get(f"{shop.url}/{article['id']}", headers=technician).status_code == 403
    assert client.get(shop.url, headers=technician).status_code == 403


def test_the_role_parts_sets_prices_and_the_desk_does_not(client, db_session, shop, seat):
    article = a.create(client, shop)
    parts = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.PARTS}))
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))

    a.change(client, shop, article, _prices(seat, purchasePrice="10"), headers=desk, status=403)
    changed = a.change(client, shop, article, _prices(seat, purchasePrice="10"), headers=parts)

    assert _at(changed, seat)["purchase"]["price"]["amount"] == "10.0000"


# --- the audit and the refresh ------------------------------------------------------------------


def test_a_price_change_is_audited_with_the_prices_in_force(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, purchasePrice="10"))
    a.change(client, shop, article, _prices(seat, purchasePrice="11"))

    events = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_type == "parts_article", AuditEvent.entity_id == uuid.UUID(article["id"]))
        .order_by(AuditEvent.id)
    ).all()

    assert [event.action for event in events] == ["create", "update"]
    assert events[1].before["prices"] == [
        {"locationId": seat, "kind": "purchase", "amount": "10.0000", "entered": None, "sequence": 1}
    ]
    assert events[1].after["prices"] == [
        {"locationId": seat, "kind": "purchase", "amount": "11.0000", "entered": None, "sequence": 2}
    ]


def test_a_refresh_enters_a_price_again_though_it_stands(client, db_session, shop, seat):
    """«A known article is taken over from a supplier again: its list price and purchase price
    are refreshed, with date and name» — the order's call (KAN-964); the rule is here."""

    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="10", listPrice="20"))

    refreshed = articles.change_article(
        db_session,
        dealership_id=shop.dealership_id,
        group_id=dealer_group_of(shop.dealership_id),
        article_id=uuid.UUID(article["id"]),
        expected_version=article["version"],
        actor_id=None,
        changes={},
        prices=[
            articles.LocationPrices(
                location_id=uuid.UUID(seat),
                prices={PriceKind.PURCHASE: Decimal(10), PriceKind.LIST: Decimal(20)},
                entered=PriceEntry.GROSS,
            )
        ],
        refresh_prices=True,
    )
    db_session.commit()

    assert refreshed.version == article["version"] + 1
    assert _rows(db_session, article["id"]) == [
        ("list", 1, Decimal("20.0000"), "gross"),
        ("list", 2, Decimal("20.0000"), "gross"),
        ("purchase", 1, Decimal("10.0000"), None),
        ("purchase", 2, Decimal("10.0000"), None),
    ]


# --- «Listenpreis bestätigen» (ruling 220) -------------------------------------------------------


def _confirm(client, shop, article, location_id, *, headers=None, version=None, status=200) -> dict:
    response = client.post(
        f"{shop.url}/{article['id']}/list-price-confirmation",
        json={"locationId": location_id},
        headers={**(headers or shop.boss), "If-Match": str(article["version"] if version is None else version)},
    )
    assert response.status_code == status, response.text
    return response.json()


def test_a_list_price_confirmed_is_not_old_any_more_and_keeps_how_it_was_typed(client, db_session, shop, seat):
    """Ruling 220: «Bestätigen» enters the list price in force again — the same amount, kept the
    same way, with today's date and the user's name — so «list price old» goes."""

    a.setting(db_session, shop, "parts.list_price_old_months", 6, location_id=seat)
    article = a.create(client, shop, **_prices(seat, entered="gross", listPrice="4.90"))
    _age(db_session, article["id"], "list", 200)
    old = a.read(client, shop, article)
    assert old["isListPriceOld"] is True
    # The Betrieb keeps prices net from now on: the confirmed price stays as it was typed.
    a.setting(db_session, shop, "parts.prices_entered", "net")

    confirmed = _confirm(client, shop, old, seat)

    assert (confirmed["isListPriceOld"], confirmed["version"]) == (False, old["version"] + 1)
    assert _at(confirmed, seat)["listPriceOld"] is False
    assert _at(confirmed, seat)["listPrice"]["amount"] == _at(old, seat)["listPrice"]["amount"]
    assert _at(confirmed, seat)["listPrice"]["entered"] == "gross"
    assert _at(confirmed, seat)["listPrice"]["since"] != _at(old, seat)["listPrice"]["since"]
    assert _at(confirmed, seat)["listPrice"]["byName"]
    assert _rows(db_session, article["id"]) == [
        ("list", 1, Decimal("4.9000"), "gross"),
        ("list", 2, Decimal("4.9000"), "gross"),
    ]
    assert a.found(client, shop, chip="list_price_old") == []
    actions = db_session.scalars(
        select(AuditEvent.action).where(AuditEvent.entity_id == uuid.UUID(article["id"])).order_by(AuditEvent.id)
    ).all()
    assert actions == ["create", "update"]


def test_only_a_list_price_that_stands_can_be_confirmed(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    article = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="3", manualPrice="5"))

    # No list price at the location, a location Parts keeps nothing for, another Betrieb's.
    foreign = str(a.seat_of(db_session, uuid.UUID(create_dealership(client))))
    for location_id in (seat, north, foreign):
        refusal = _confirm(client, shop, article, location_id, status=422)
        assert refusal["error"]["details"] == {"reason": "parts_list_price_missing", "field": "locationId"}
    # A list price taken away is none.
    priced = a.change(client, shop, article, _prices(seat, entered="gross", listPrice="4.90"))
    gone = a.change(client, shop, priced, _prices(seat, listPrice=None))
    assert _confirm(client, shop, gone, seat, status=422)["error"]["details"]["reason"] == "parts_list_price_missing"
    assert a.read(client, shop, gone)["version"] == gone["version"]


def test_a_confirmation_takes_if_match_and_the_right_to_change_prices(client, db_session, shop, seat):
    article = a.create(client, shop, **_prices(seat, entered="gross", listPrice="4.90"))
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))
    parts_store = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.PARTS}))

    _confirm(client, shop, article, seat, version=article["version"] + 1, status=409)
    _confirm(client, shop, article, seat, headers=desk, status=403)
    confirmed = _confirm(client, shop, article, seat, headers=parts_store)

    assert confirmed["version"] == article["version"] + 1
    assert len(_rows(db_session, article["id"])) == 2


def test_without_the_right_no_sales_price_worked_out_from_the_purchase_price(client, db_session, shop, seat, monkeypatch):
    """Check 153 («no purchase price and no cost»): a proposal from the purchase price and the
    group's markup gives the purchase price back to whoever reads the markup, so it is left out
    with the purchase price. A proposal from a list price or a price by hand stays."""

    _markup(db_session, shop, "40")
    only_bought = a.create(client, shop, "GL-H7-55W", "Glühlampe H7 55 W", **_prices(seat, purchasePrice="11.20"))
    listed = a.create(client, shop, **_prices(seat, entered="gross", purchasePrice="11.20", listPrice="24.50"))
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))
    assert _at(a.read(client, shop, only_bought, headers=desk), seat)["salesPrice"]["source"] == "purchase_markup"
    row = permissions.CAPABILITY_MATRIX["parts_purchase_prices"]
    monkeypatch.setitem(
        permissions.CAPABILITY_MATRIX,
        "parts_purchase_prices",
        permissions.Capability(read_roles=row.read_roles - {AccessRole.AFTERSALES}, write_roles=row.write_roles),
    )

    seen = a.read(client, shop, only_bought, headers=desk)

    assert (_at(seen, seat)["purchase"], _at(seen, seat)["salesPrice"]) == (None, None)
    assert "11.2" not in str(seen) and "15.68" not in str(seen)
    assert _at(a.read(client, shop, listed, headers=desk), seat)["salesPrice"]["source"] == "list"
    # The manager still sees both.
    assert _at(a.read(client, shop, only_bought), seat)["salesPrice"]["amount"] == "15.68"
