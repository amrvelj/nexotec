"""KAN-1018 (ruling 235, slice 2 section 3.1 «Quantities»): a unit's «takes decimals» is turned
off only while nothing in the unit holds a fraction. Otherwise 409 `parts_unit_fractions_held`
names how many articles hold one — in a purchase unit's content or in a shelf row's minimum or
target — and they are corrected first."""

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from tests import parts_support as p
from tests.parts import article_support as a


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    """A Betrieb with Aftersales and the module Parts (the shelf needs it)."""

    return a.make_shop(client, db_session, p.betrieb(client, db_session, modules=p.WITH_PARTS))


def _unit(client, shop: a.Shop, unit_id: str) -> dict:
    response = client.get(f"{p.base(shop.dealership_id)}/units", headers=shop.boss)
    assert response.status_code == 200, response.text
    (unit,) = [item for item in response.json()["items"] if item["id"] == unit_id]
    return unit


def _whole_only(client, shop: a.Shop, unit_id: str):
    unit = _unit(client, shop, unit_id)
    return client.patch(
        f"{p.base(shop.dealership_id)}/units/{unit_id}",
        json={"takesDecimals": False},
        headers={**shop.boss, "If-Match": str(unit["version"])},
    )


def _details(response) -> dict:
    return response.json()["error"]["details"]


def test_a_fraction_in_a_purchase_units_content_refuses_turning_decimals_off(client, db_session, shop):
    a.create(client, shop, "OL-1", "Motoröl", unitId=shop.litre, purchaseUnitName="Kanister", purchaseUnitContent="4.5")
    a.create(client, shop, "OL-2", "Getriebeöl", unitId=shop.litre, purchaseUnitName="Kanister", purchaseUnitContent="5")
    before = _unit(client, shop, shop.litre)

    refused = _whole_only(client, shop, shop.litre)

    assert refused.status_code == 409, refused.text
    assert _details(refused) == {"reason": "parts_unit_fractions_held", "field": "takesDecimals", "articles": 1}
    # Nothing changed and nothing was audited.
    assert _unit(client, shop, shop.litre) == before
    assert not db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_unit", AuditEvent.action == "update")
    ).all()


def test_a_fraction_in_a_shelf_level_counts_once_per_article(client, db_session, shop):
    seat = a.seat(db_session, shop)
    second = a.location(db_session, shop, "Filiale")
    a.create_stock(
        client,
        shop,
        "OL-1",
        "Motoröl",
        unitId=shop.litre,
        locations=[
            {"locationId": seat, "storagePlace": "A1", "minimum": "2.5"},
            {"locationId": second, "storagePlace": "B1", "minimum": "1", "target": "7.25"},
        ],
    )
    a.create_stock(
        client, shop, "OL-2", "Bremsflüssigkeit", unitId=shop.litre, locations=[{"locationId": seat, "storagePlace": "A2", "target": "0.5"}]
    )

    refused = _whole_only(client, shop, shop.litre)

    assert refused.status_code == 409, refused.text
    assert _details(refused)["articles"] == 2


def test_once_the_fractions_are_corrected_the_unit_takes_whole_numbers_only(client, db_session, shop):
    article = a.create(client, shop, "OL-1", "Motoröl", unitId=shop.litre, purchaseUnitName="Kanister", purchaseUnitContent="4.5")
    assert _whole_only(client, shop, shop.litre).status_code == 409

    a.change(client, shop, article, {"purchaseUnitContent": "5"})
    turned = _whole_only(client, shop, shop.litre)

    assert turned.status_code == 200, turned.text
    assert turned.json()["takesDecimals"] is False


def test_whole_figures_and_other_units_and_other_betriebe_do_not_count(client, db_session, shop):
    seat = a.seat(db_session, shop)
    # Whole figures written with decimals are whole.
    a.create(client, shop, "OL-1", "Motoröl", unitId=shop.litre, purchaseUnitName="Kanister", purchaseUnitContent="5.000")
    a.create_stock(client, shop, "OL-2", "Öl", unitId=shop.litre, locations=[{"locationId": seat, "storagePlace": "A", "minimum": "0", "target": "3"}])
    # A fraction in another unit of the Betrieb.
    other_unit = a.unit(client, shop.dealership_id, shop.boss, "m", takes_decimals=True)
    a.create(client, shop, "KB-1", "Kabel", unitId=other_unit, purchaseUnitName="Rolle", purchaseUnitContent="2.5")
    # A fraction in another Betrieb's own litre.
    other = a.make_shop(client, db_session)
    a.create(client, other, "OL-1", "Motoröl", unitId=other.litre, purchaseUnitName="Kanister", purchaseUnitContent="4.5")

    turned = _whole_only(client, shop, shop.litre)

    assert turned.status_code == 200, turned.text


def test_a_merged_article_does_not_hold_the_unit(client, db_session, shop):
    """A merged article is unchangeable (ruling 205), so it could never be corrected; its shelf
    rows moved to the article it went into."""

    survivor = a.create(client, shop, "OL-1", "Motoröl", unitId=shop.litre)
    merged = a.create(client, shop, "OL-1-ALT", "Motoröl alt", unitId=shop.litre, purchaseUnitName="Kanister", purchaseUnitContent="4.5")
    response = client.post(
        f"{shop.url}/{survivor['id']}/merge",
        json={"articleId": merged["id"], "articleVersion": merged["version"]},
        headers={**shop.boss, "If-Match": str(survivor["version"])},
    )
    assert response.status_code == 200, response.text

    assert _whole_only(client, shop, shop.litre).status_code == 200


def test_turning_decimals_on_and_renaming_are_never_refused(client, shop):
    a.create(client, shop, "OL-1", "Motoröl", unitId=shop.litre, purchaseUnitName="Kanister", purchaseUnitContent="4.5")
    unit = _unit(client, shop, shop.litre)
    renamed = client.patch(
        f"{p.base(shop.dealership_id)}/units/{shop.litre}",
        json={"name": "Liter", "takesDecimals": True},
        headers={**shop.boss, "If-Match": str(unit["version"])},
    )
    assert renamed.status_code == 200, renamed.text
