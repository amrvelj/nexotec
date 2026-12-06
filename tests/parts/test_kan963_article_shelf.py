"""KAN-963: «keep on the shelf» (slice 2, sections 3.1 «A stock article», 3.19 and 5; ADR-258,
ADR-267 (6)) — the stock article and where it is kept: a storage place per location, minimum
and target (check 197), the preferred supplier, the tick «in the house» (ruling 192), the
module Parts as the second gate, the search by storage place, and a contact merge."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.parts import consumers
from app.parts.models.article_location import ArticleLocation, PartsLocation
from app.parts.models.supplier import Supplier
from tests import parts_support as p
from tests.identity_support import create_dealership
from tests.parts import article_support as a
from tests.parts.test_kan963_suppliers import _merged
from tests.stock_support import supplier_contact


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    """A Betrieb with Aftersales and the module Parts."""

    return a.make_shop(client, db_session, p.betrieb(client, db_session, modules=p.WITH_PARTS))


@pytest.fixture()
def seat(db_session, shop) -> str:
    return a.seat(db_session, shop)


def _supplier(db_session, shop, name="Teile Muster AG", **kwargs) -> str:
    contact_id = supplier_contact(db_session, tenant_id=shop.dealership_id, name=name, business=True, **kwargs)
    db_session.commit()
    return str(contact_id)


def _shelf(article: dict, location_id: str) -> dict | None:
    (location,) = [item for item in article["locations"] if item["locationId"] == location_id]
    return location["shelf"]


def _rows(db_session) -> list[tuple[str, Decimal | None, Decimal | None]]:
    db_session.expire_all()
    return [
        (row.storage_place, row.minimum, row.target)
        for row in db_session.scalars(select(ArticleLocation).order_by(ArticleLocation.id))
    ]


# --- a stock article ----------------------------------------------------------------------------


def test_a_new_stock_article_is_kept_where_the_request_says(client, db_session, shop, seat):
    supplier = _supplier(db_session, shop)

    article = a.create_stock(
        client,
        shop,
        "OL-5W30-LL",
        "Motoröl 5W-30 Longlife",
        unitId=shop.litre,
        locations=[
            {
                "locationId": seat,
                "storagePlace": "  Öllager ",
                "minimum": "60",
                "target": "200.5",
                "preferredSupplierContactId": supplier,
            }
        ],
    )

    assert article["kind"] == "stock"
    assert _shelf(article, seat) == {
        "storagePlace": "Öllager",
        "minimum": "60.000",
        "target": "200.500",
        "preferredSupplierContactId": supplier,
        "preferredSupplierName": "Teile Muster AG",
    }
    # The supplier got his parts row; the location its own.
    assert [str(row.contact_id) for row in db_session.scalars(select(Supplier))] == [supplier]
    assert [str(row.location_id) for row in db_session.scalars(select(PartsLocation))] == [seat]
    assert a.read(client, shop, article) == article


def test_a_stock_article_without_a_storage_place_is_refused(client, db_session, shop, seat):
    """Check 197."""

    for place in (None, "", "   "):
        location = {"locationId": seat, "minimum": "2"} | ({"storagePlace": place} if place is not None else {})
        refusal = a.create_stock(client, shop, locations=[location], status=422)
        assert refusal["error"]["details"] == {
            "reason": "parts_storage_place_required",
            "field": "locations.0.storagePlace",
        }
    # No location at all is the schema's refusal.
    a.create_stock(client, shop, locations=[], status=422)
    assert a.found(client, shop) == []
    assert _rows(db_session) == []


def test_keep_on_the_shelf_makes_an_article_a_stock_article(client, db_session, shop, seat):
    article = a.create(client, shop)
    assert article["kind"] == "without_stock"

    nowhere = a.keep(client, shop, article, [], status=422)
    assert nowhere["error"]["details"] == {"reason": "parts_storage_place_required", "field": "locations"}
    unplaced = a.keep(client, shop, article, [{"locationId": seat}], status=422)
    assert unplaced["error"]["details"]["field"] == "locations.0.storagePlace"
    assert a.read(client, shop, article)["kind"] == "without_stock"

    kept = a.keep(client, shop, article, [{"locationId": seat, "storagePlace": "R3-F2"}])

    assert (kept["kind"], kept["version"]) == ("stock", article["version"] + 1)
    assert _shelf(kept, seat) == {
        "storagePlace": "R3-F2",
        "minimum": None,
        "target": None,
        "preferredSupplierContactId": None,
        "preferredSupplierName": None,
    }
    assert a.found(client, shop, chip="without_stock") == []


def test_a_save_that_does_not_touch_minimum_and_target_leaves_them_as_they_were(client, db_session, shop, seat):
    """Check 197."""

    article = a.create_stock(
        client, shop, locations=[{"locationId": seat, "storagePlace": "R3-F2", "minimum": "2", "target": "6"}]
    )

    moved = a.keep(client, shop, article, [{"locationId": seat, "storagePlace": "R4-F1"}])
    assert _shelf(moved, seat) | {"storagePlace": None} == _shelf(article, seat) | {"storagePlace": None}
    assert _shelf(moved, seat)["storagePlace"] == "R4-F1"

    # Neither does a save of the article, nor one that names the location and nothing else.
    renamed = a.change(client, shop, moved, {"name": "Bremsbeläge vorne"})
    assert _shelf(renamed, seat) == _shelf(moved, seat)
    assert a.keep(client, shop, renamed, [{"locationId": seat}]) == renamed
    assert a.keep(client, shop, renamed, []) == renamed
    assert _rows(db_session) == [("R4-F1", Decimal("2.000"), Decimal("6.000"))]

    # Named with nothing, a level is cleared; the storage place cannot be.
    cleared = a.keep(client, shop, renamed, [{"locationId": seat, "minimum": None}])
    assert (_shelf(cleared, seat)["minimum"], _shelf(cleared, seat)["target"]) == (None, "6.000")
    refusal = a.keep(client, shop, cleared, [{"locationId": seat, "storagePlace": " "}], status=422)
    assert refusal["error"]["details"]["reason"] == "parts_storage_place_required"


def test_a_target_below_the_minimum_is_refused(client, db_session, shop, seat):
    """Check 197 — also when only one of the two is named and the other stands."""

    refusal = a.create_stock(
        client, shop, locations=[{"locationId": seat, "storagePlace": "R3", "minimum": "6", "target": "5"}], status=422
    )
    assert refusal["error"]["details"] == {
        "reason": "parts_target_below_minimum",
        "field": "locations.0.target",
        "minimum": "6",
        "target": "5",
    }

    article = a.create_stock(
        client, shop, locations=[{"locationId": seat, "storagePlace": "R3", "minimum": "2", "target": "6"}]
    )
    for change in ({"minimum": "7"}, {"target": "1"}):
        refusal = a.keep(client, shop, article, [{"locationId": seat, **change}], status=422)
        assert refusal["error"]["details"]["reason"] == "parts_target_below_minimum"
    # Equal is not below; a target alone or a minimum alone is fine.
    equal = a.keep(client, shop, article, [{"locationId": seat, "minimum": "6"}])
    assert (_shelf(equal, seat)["minimum"], _shelf(equal, seat)["target"]) == ("6.000", "6.000")
    alone = a.keep(client, shop, equal, [{"locationId": seat, "target": None, "minimum": "9"}])
    assert (_shelf(alone, seat)["minimum"], _shelf(alone, seat)["target"]) == ("9.000", None)


@pytest.mark.parametrize(
    "level, reason",
    [("-1", "parts_level_below_zero"), ("1.5", "parts_quantity_not_whole")],
)
def test_a_level_is_zero_or_above_and_whole_where_the_unit_takes_no_decimals(client, shop, seat, level, reason):
    for name in ("minimum", "target"):
        refusal = a.create_stock(
            client, shop, locations=[{"locationId": seat, "storagePlace": "R3", name: level}], status=422
        )
        assert refusal["error"]["details"] == {"reason": reason, "field": f"locations.0.{name}"}


def test_zero_is_a_level_and_a_unit_with_decimals_takes_a_fraction(client, shop, seat):
    article = a.create_stock(
        client,
        shop,
        unitId=shop.litre,
        locations=[{"locationId": seat, "storagePlace": "Öllager", "minimum": "0", "target": "0.5"}],
    )

    assert (_shelf(article, seat)["minimum"], _shelf(article, seat)["target"]) == ("0.000", "0.500")


def test_a_unit_without_decimals_cannot_follow_a_level_with_a_fraction(client, shop, seat):
    article = a.create_stock(
        client,
        shop,
        unitId=shop.litre,
        locations=[{"locationId": seat, "storagePlace": "Öllager", "minimum": "0.5"}],
    )

    refusal = a.change(client, shop, article, {"unitId": shop.piece}, status=422)

    assert refusal["error"]["details"] == {"reason": "parts_quantity_not_whole", "field": "unitId"}


# --- per location --------------------------------------------------------------------------------


def test_an_article_is_kept_at_each_location_with_its_own_place(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    article = a.create_stock(client, shop, locations=[{"locationId": seat, "storagePlace": "R3-F2", "minimum": "2"}])

    both = a.keep(client, shop, article, [{"locationId": north, "storagePlace": "N1", "minimum": "1"}])

    assert {item["locationId"]: item["shelf"]["storagePlace"] for item in both["locations"]} == {
        seat: "R3-F2",
        north: "N1",
    }
    # Names come from Parts' own rows, in their order.
    assert [item["locationName"] for item in both["locations"]] == sorted(
        item["locationName"] for item in both["locations"]
    )
    twice = a.keep(
        client,
        shop,
        both,
        [{"locationId": north, "minimum": "3"}, {"locationId": north, "minimum": "4"}],
        status=422,
    )
    assert twice["error"]["details"] == {"reason": "parts_location_twice", "field": "locations.1.locationId"}


def test_a_location_of_another_betrieb_is_not_one_of_this_business(client, db_session, shop):
    foreign = str(a.seat_of(db_session, uuid.UUID(create_dealership(client))))

    refusal = a.create_stock(client, shop, locations=[{"locationId": foreign, "storagePlace": "R1"}], status=422)

    assert refusal["error"]["details"] == {
        "reason": "unknown_location",
        "field": "locations.0.locationId",
        "locationId": foreign,
    }
    assert a.found(client, shop) == []


# --- off the shelf again -------------------------------------------------------------------------


def test_taken_off_one_shelf_the_article_stays_a_stock_article_and_off_the_last_it_is_none(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    article = a.create_stock(
        client,
        shop,
        locations=[
            {"locationId": seat, "storagePlace": "R3-F2", "minimum": "2"},
            {"locationId": north, "storagePlace": "N1"},
        ],
    )

    one = a.off_the_shelf(client, shop, article, north)
    assert (one["kind"], [item["locationId"] for item in one["locations"]]) == ("stock", [seat])
    # Not kept there: nothing to do.
    assert a.off_the_shelf(client, shop, one, north) == one

    none = a.off_the_shelf(client, shop, one, seat)
    assert (none["kind"], none["locations"], none["version"]) == ("without_stock", [], one["version"] + 1)
    assert _rows(db_session) == []


def test_without_stock_keeping_again_the_article_keeps_its_prices_and_loses_its_shelf_rows(client, db_session, shop, seat):
    article = a.create_stock(
        client,
        shop,
        locations=[{"locationId": seat, "storagePlace": "R3-F2", "minimum": "2"}],
        prices=[{"locationId": seat, "purchasePrice": "10"}],
    )

    back = a.off_the_shelf(client, shop, article)

    assert back["kind"] == "without_stock"
    (location,) = back["locations"]
    assert (location["shelf"], location["purchase"]["price"]["amount"]) == (None, "10.0000")
    assert _rows(db_session) == []
    assert a.off_the_shelf(client, shop, back) == back
    # And on the shelf again it needs its storage place again.
    assert a.keep(client, shop, back, [{"locationId": seat}], status=422)["error"]["details"]["reason"] == (
        "parts_storage_place_required"
    )


def test_stock_keeping_takes_the_version_it_read(client, shop, seat):
    article = a.create(client, shop)
    a.change(client, shop, article, {"name": "Bremsbeläge vorne"})

    stale = a.keep(client, shop, article, [{"locationId": seat, "storagePlace": "R3"}], status=409)

    assert stale["error"]["details"] == {"ifMatchVersion": article["version"], "currentVersion": article["version"] + 1}
    url = f"{shop.url}/{article['id']}/stock-keeping"
    assert client.put(url, json={"locations": []}, headers=shop.boss).status_code == 400
    assert client.delete(url, headers=shop.boss).status_code == 400
    assert client.delete(f"{url}/{seat}", headers=shop.boss).status_code == 400


# --- «in the house» (ruling 192) -----------------------------------------------------------------


def test_a_stock_article_cannot_carry_the_tick_in_the_house_either_way(client, db_session, shop, seat):
    placed = [{"locationId": seat, "storagePlace": "R3"}]
    expected = {"reason": "parts_in_house_stock_article", "field": "inHouse"}

    assert a.create_stock(client, shop, inHouse=True, locations=placed, status=422)["error"]["details"] == expected
    in_house = a.create(client, shop, "WD-40", "Kriechöl", inHouse=True)
    assert a.keep(client, shop, in_house, placed, status=422)["error"]["details"] == expected
    stock = a.create_stock(client, shop, locations=placed)
    assert a.change(client, shop, stock, {"inHouse": True}, status=422)["error"]["details"] == expected
    assert _rows(db_session) == [("R3", None, None)]


# --- the preferred supplier ----------------------------------------------------------------------


def test_the_preferred_supplier_is_a_business_holding_the_role_and_can_be_taken_away(client, db_session, shop, seat):
    supplier = _supplier(db_session, shop)
    private = str(supplier_contact(db_session, tenant_id=shop.dealership_id, name="Hans Muster", business=False))
    db_session.commit()
    article = a.create_stock(client, shop, locations=[{"locationId": seat, "storagePlace": "R3"}])

    refusal = a.keep(client, shop, article, [{"locationId": seat, "preferredSupplierContactId": private}], status=409)
    assert refusal["error"]["details"]["reason"] == "parts_supplier_business_required"
    unknown = a.keep(
        client, shop, article, [{"locationId": seat, "preferredSupplierContactId": str(uuid.uuid4())}], status=422
    )
    assert unknown["error"]["details"] == {
        "reason": "parts_article_supplier_unknown",
        "field": "locations.0.preferredSupplierContactId",
    }

    preferred = a.keep(client, shop, article, [{"locationId": seat, "preferredSupplierContactId": supplier}])
    assert _shelf(preferred, seat)["preferredSupplierName"] == "Teile Muster AG"
    # Named again as he stands: nothing changes.
    assert a.keep(client, shop, preferred, [{"locationId": seat, "preferredSupplierContactId": supplier}]) == preferred

    without = a.keep(client, shop, preferred, [{"locationId": seat, "preferredSupplierContactId": None}])
    assert _shelf(without, seat)["preferredSupplierContactId"] is None


def test_a_contact_merge_moves_the_preferred_supplier_to_the_survivor(client, db_session, shop, seat):
    duplicate = _supplier(db_session, shop, "Teile Keler AG")
    survivor = _supplier(db_session, shop, "Teile Keller AG")
    other = a.create(client, shop, "FI-OEL-2241", "Ölfilter", supplierNumbers=[{"supplierContactId": survivor, "number": "K-1"}])
    article = a.create_stock(
        client, shop, locations=[{"locationId": seat, "storagePlace": "R3", "preferredSupplierContactId": duplicate}]
    )

    consumers.handle_contact_merged_message(db_session, _merged(db_session, shop.dealership_id, duplicate=duplicate, survivor=survivor))
    db_session.commit()

    after = a.read(client, shop, article)
    assert _shelf(after, seat)["preferredSupplierContactId"] == survivor
    assert [str(row.contact_id) for row in db_session.scalars(select(Supplier))] == [survivor]
    assert a.read(client, shop, other)["supplierNumbers"][0]["supplierContactId"] == survivor


# --- the search ----------------------------------------------------------------------------------


def test_the_search_also_finds_by_storage_place(client, db_session, shop, seat):
    a.create_stock(client, shop, "OL-5W30-LL", "Motoröl", locations=[{"locationId": seat, "storagePlace": "Öllager R3-F2"}])
    a.create(client, shop, "FI-OEL-2241", "Ölfilter")

    assert a.found(client, shop, "oellager") == ["OL-5W30-LL"]
    assert a.found(client, shop, "r3f2") == ["OL-5W30-LL"]
    moved = a.keep(client, shop, a.read_by_number(client, shop, "OL-5W30-LL"), [{"locationId": seat, "storagePlace": "Keller"}])
    assert a.found(client, shop, "oellager") == []
    assert a.found(client, shop, "keller") == ["OL-5W30-LL"]
    a.off_the_shelf(client, shop, moved)
    assert a.found(client, shop, "keller") == []


# --- the module Parts and the rights -------------------------------------------------------------


def test_without_the_module_parts_no_article_is_kept_on_the_shelf(client, db_session):
    plain = a.make_shop(client, db_session)  # Aftersales alone
    seat = a.seat(db_session, plain)
    article = a.create(client, plain)
    placed = [{"locationId": seat, "storagePlace": "R3"}]
    version = {"If-Match": str(article["version"])}
    url = f"{plain.url}/{article['id']}/stock-keeping"

    assert a.create_stock(client, plain, "X-1", locations=placed, status=404)
    assert client.put(url, json={"locations": placed}, headers=plain.boss | version).status_code == 404
    assert client.delete(url, headers=plain.boss | version).status_code == 404
    assert client.delete(f"{url}/{seat}", headers=plain.boss | version).status_code == 404
    # The article itself, and its prices, are every Betrieb's with Aftersales.
    priced = a.change(client, plain, article, {"prices": [{"locationId": seat, "purchasePrice": "10"}]})
    assert priced["locations"][0]["shelf"] is None


def test_the_role_parts_keeps_on_the_shelf_and_the_desk_and_the_technician_do_not(client, db_session, shop, seat):
    article = a.create(client, shop)
    placed = [{"locationId": seat, "storagePlace": "R3"}]

    for role in (AccessRole.AFTERSALES, AccessRole.AUDITOR, AccessRole.TECHNICIAN):
        nobody = p.headers(client, db_session, shop.dealership_id, roles=frozenset({role}))
        a.keep(client, shop, article, placed, headers=nobody, status=403)
        a.create_stock(client, shop, "X-1", locations=placed, headers=nobody, status=403)
        a.off_the_shelf(client, shop, article, headers=nobody, status=403)
    parts = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.PARTS}))

    assert a.keep(client, shop, article, placed, headers=parts)["kind"] == "stock"


def test_another_betriebs_article_is_404(client, db_session, shop, seat):
    other = a.make_shop(client, db_session, p.betrieb(client, db_session, modules=p.WITH_PARTS))
    article = a.create(client, other)

    response = client.put(
        f"{shop.url}/{article['id']}/stock-keeping",
        json={"locations": [{"locationId": seat, "storagePlace": "R3"}]},
        headers=shop.boss | {"If-Match": str(article["version"])},
    )

    assert response.status_code == 404


def test_shelf_changes_are_audited_on_the_article(client, db_session, shop, seat):
    article = a.create(client, shop)
    kept = a.keep(client, shop, article, [{"locationId": seat, "storagePlace": "R3", "minimum": "2"}])
    a.off_the_shelf(client, shop, kept)

    events = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_type == "parts_article", AuditEvent.entity_id == uuid.UUID(article["id"]))
        .order_by(AuditEvent.id)
    ).all()

    assert [event.action for event in events] == ["create", "update", "update"]
    assert (events[1].before["kind"], events[1].after["kind"]) == ("without_stock", "stock")
    assert events[1].after["shelf"] == [
        {"locationId": seat, "storagePlace": "R3", "minimum": "2.000", "target": None, "preferredSupplierContactId": None}
    ]
    assert (events[2].after["kind"], events[2].after["shelf"]) == ("without_stock", [])
