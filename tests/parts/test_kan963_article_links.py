"""KAN-963: an article's links to other articles (slice 2, section 3.1, decisions 121 and 178;
Anto's ruling 205; ADR-267 (6), (o)–(s)) — «replaced by» and the search that offers the
successor (check 196, this ticket's share: how many of the old one are on hand needs the shelf's
stock, KAN-965 and KAN-1007), alternatives read both ways, merging two articles that are the
same part, and a supplier's articles (T15)."""

import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.parts.models.article import Article, ArticleAlternative
from app.parts.models.article_location import ArticleLocation, ArticlePrice
from app.parts.services import article_prices
from tests import parts_support as p
from tests.parts import article_support as a
from tests.stock_support import supplier_contact


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    shop = a.make_shop(client, db_session, p.betrieb(client, db_session, modules=p.WITH_PARTS))
    a.setting(db_session, shop, "parts.prices_entered", "gross")
    return shop


@pytest.fixture()
def seat(db_session, shop) -> str:
    return a.seat(db_session, shop)


def _supplier(db_session, shop, name: str) -> str:
    contact_id = supplier_contact(db_session, tenant_id=shop.dealership_id, name=name, business=True)
    db_session.commit()
    return str(contact_id)


def _actions(db_session, article_id) -> list[str]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(AuditEvent.action).where(AuditEvent.entity_id == uuid.UUID(str(article_id))).order_by(AuditEvent.id)
        )
    )


def _reason(response) -> str | None:
    return (response.json()["error"].get("details") or {}).get("reason")


def _merge(client, shop, survivor, other, *, headers=None, version=None, other_version=None, status=200):
    response = client.post(
        f"{shop.url}/{survivor['id']}/merge",
        json={"articleId": other["id"], "articleVersion": other["version"] if other_version is None else other_version},
        headers={**(headers or shop.boss), "If-Match": str(survivor["version"] if version is None else version)},
    )
    assert response.status_code == status, response.text
    return response.json()


# --- «replaced by» ------------------------------------------------------------------------------


def test_check_196_the_old_number_finds_the_article_and_names_its_successor(client, db_session, shop):
    """Check 196, this ticket's share: searching the old number offers the successor. How many of
    the old one are on hand is the shelf's (KAN-965, KAN-1007)."""

    old = a.create(client, shop, "BB-V-1182", "Bremsbeläge vorne (Satz)")
    new = a.create(client, shop, "BB-V-2290", "Bremsbeläge vorne (Satz), neu")

    replaced = a.change(client, shop, old, {"replacedByArticleId": new["id"]})

    assert replaced["version"] == old["version"] + 1
    assert replaced["replacedBy"] == {"articleId": new["id"], "number": "BB-V-2290", "name": new["name"], "isActive": True}
    (row,) = [item for item in a.page(client, shop, q="bbv1182")]
    assert (row["number"], row["replacedByNumber"]) == ("BB-V-1182", "BB-V-2290")
    assert a.found(client, shop, filter="replacedByNumber:contains:2290") == ["BB-V-1182"]
    assert _actions(db_session, old["id"]) == ["create", "update"]
    # The successor itself names no predecessor; nothing else moved.
    assert a.read(client, shop, new)["version"] == new["version"]
    cleared = a.change(client, shop, replaced, {"replacedByArticleId": None})
    assert (cleared["replacedBy"], cleared["replacedByNumber"]) == (None, None)


def test_a_successor_is_another_live_article_of_the_betrieb_and_leads_nowhere_back(client, db_session, shop):
    first = a.create(client, shop, "A-1", "Erster")
    second = a.create(client, shop, "A-2", "Zweiter")
    third = a.create(client, shop, "A-3", "Dritter")
    foreign = a.create(client, a.make_shop(client, db_session), "F-1", "Fremd")

    assert a.reason(a.change(client, shop, first, {"replacedByArticleId": first["id"]}, status=422)) == "parts_successor_itself"
    assert (
        a.reason(a.change(client, shop, first, {"replacedByArticleId": foreign["id"]}, status=422))
        == "parts_successor_unknown"
    )
    assert (
        a.reason(a.change(client, shop, first, {"replacedByArticleId": str(uuid.uuid4())}, status=422))
        == "parts_successor_unknown"
    )
    first = a.change(client, shop, first, {"replacedByArticleId": second["id"]})
    second = a.change(client, shop, second, {"replacedByArticleId": third["id"]})

    refusal = a.change(client, shop, third, {"replacedByArticleId": first["id"]}, status=422)
    assert refusal["error"]["details"] == {"reason": "parts_successor_cycle", "field": "replacedByArticleId"}
    assert a.read(client, shop, third)["replacedBy"] is None


# --- alternatives -------------------------------------------------------------------------------


def test_alternatives_are_read_both_ways_and_belong_to_the_save_that_names_them(client, db_session, shop):
    bosch = a.create(client, shop, "BB-B-1", "Bremsbeläge Bosch")
    ate = a.create(client, shop, "BB-A-1", "Bremsbeläge ATE")
    textar = a.create(client, shop, "BB-T-1", "Bremsbeläge Textar")

    linked = a.change(client, shop, bosch, {"alternativeArticleIds": [ate["id"], textar["id"], ate["id"]]})

    assert [item["number"] for item in linked["alternatives"]] == ["BB-A-1", "BB-T-1"]
    assert linked["version"] == bosch["version"] + 1
    # Read from the other side; its own version stays, its history says so.
    from_ate = a.read(client, shop, ate)
    assert ([item["number"] for item in from_ate["alternatives"]], from_ate["version"]) == (["BB-B-1"], ate["version"])
    assert _actions(db_session, ate["id"]) == ["create", "alternative_linked"]
    assert len(db_session.scalars(select(ArticleAlternative)).all()) == 2

    # The whole list: ATE goes, Textar stays; the same list again writes nothing.
    fewer = a.change(client, shop, linked, {"alternativeArticleIds": [textar["id"]]})
    assert [item["number"] for item in fewer["alternatives"]] == ["BB-T-1"]
    assert a.read(client, shop, ate)["alternatives"] == []
    assert _actions(db_session, ate["id"])[-1] == "alternative_unlinked"
    assert a.change(client, shop, fewer, {"alternativeArticleIds": [textar["id"]]}) == fewer
    # Named from the other side, the pair is the same one.
    a.change(client, shop, a.read(client, shop, textar), {"alternativeArticleIds": [bosch["id"]]})
    assert len(db_session.scalars(select(ArticleAlternative)).all()) == 1


def test_an_alternative_is_another_live_article_of_the_betrieb(client, db_session, shop):
    article = a.create(client, shop, "BB-B-1", "Bremsbeläge Bosch")
    other = a.create(client, shop, "BB-A-1", "Bremsbeläge ATE")
    foreign = a.create(client, a.make_shop(client, db_session), "F-1", "Fremd")

    itself = a.change(client, shop, article, {"alternativeArticleIds": [other["id"], article["id"]]}, status=422)
    assert itself["error"]["details"] == {"reason": "parts_alternative_itself", "field": "alternativeArticleIds.1"}
    unknown = a.change(client, shop, article, {"alternativeArticleIds": [foreign["id"]]}, status=422)
    assert unknown["error"]["details"] == {"reason": "parts_alternative_unknown", "field": "alternativeArticleIds.0"}
    assert db_session.scalars(select(ArticleAlternative)).all() == []


# --- merging two articles (ruling 205) ----------------------------------------------------------


def test_a_merge_keeps_the_chosen_article_and_takes_the_others_numbers_shelf_and_links(client, db_session, shop, seat):
    north = a.location(db_session, shop, "Filiale Nord")
    bosch = _supplier(db_session, shop, "Bosch Teile AG")
    keller = _supplier(db_session, shop, "Keller AG")
    stays = a.create_stock(
        client,
        shop,
        "OL-5W30",
        "Motoröl 5W-30",
        unitId=shop.litre,
        supplierNumbers=[{"supplierContactId": bosch, "number": "B-1"}],
        locations=[{"locationId": seat, "storagePlace": "Öllager"}],
        prices=[{"locationId": seat, "entered": "gross", "listPrice": "12.00"}],
    )
    goes = a.create_stock(
        client,
        shop,
        "OEL-530-LL",
        "Öl 5W30 LL",
        unitId=shop.litre,
        manufacturer="Motul",
        manufacturerNumber="M-530",
        supplierNumbers=[{"supplierContactId": bosch, "number": "B-9"}, {"supplierContactId": keller, "number": "K-1"}],
        locations=[{"locationId": seat, "storagePlace": "Keller"}, {"locationId": north, "storagePlace": "N1"}],
        prices=[{"locationId": seat, "entered": "gross", "listPrice": "9.00"}, {"locationId": north, "entered": "gross", "listPrice": "10.00"}],
    )
    alternative = a.create(client, shop, "OL-CASTROL", "Castrol 5W-30", unitId=shop.litre)
    goes = a.change(client, shop, goes, {"alternativeArticleIds": [alternative["id"]]})
    older = a.create(client, shop, "OL-ALT", "Altes Öl", unitId=shop.litre)
    older = a.change(client, shop, older, {"replacedByArticleId": goes["id"]})

    merged = _merge(client, shop, stays, goes)

    assert (merged["number"], merged["name"], merged["version"]) == ("OL-5W30", "Motoröl 5W-30", stays["version"] + 1)
    # Its own number for Bosch stays; Keller's comes over.
    assert {(item["supplierName"], item["number"]) for item in merged["supplierNumbers"]} == {
        ("Bosch Teile AG", "B-1"),
        ("Keller AG", "K-1"),
    }
    # Kept at both locations: its own place where it had one, the other's where it had none.
    shelf = {item["locationId"]: (item["shelf"] or {}).get("storagePlace") for item in merged["locations"]}
    assert (merged["kind"], shelf[seat], shelf[north]) == ("stock", "Öllager", "N1")
    # Its prices stay; the other's rows are its history, unchanged.
    prices = {item["locationId"]: item["listPrice"] for item in merged["locations"]}
    assert prices[seat]["amount"] == "12.0000" and prices[north] is None
    history = article_prices.price_history(db_session, db_session.get(Article, uuid.UUID(stays["id"])))
    assert sorted(str(row.amount) for row in history) == ["10.0000", "12.0000", "9.0000"]
    assert {str(row.article_id) for row in db_session.scalars(select(ArticlePrice))} == {stays["id"], goes["id"]}
    # The links follow the one that stays.
    assert [item["number"] for item in merged["alternatives"]] == ["OL-CASTROL"]
    assert a.read(client, shop, older)["replacedBy"]["number"] == "OL-5W30"
    # The other is inactive, names the one that stays, is no longer listed — and its numbers find it.
    gone = a.read(client, shop, goes)
    assert (gone["isActive"], gone["kind"], gone["mergedInto"]["number"]) == (False, "without_stock", "OL-5W30")
    assert a.found(client, shop) == ["OL-5W30", "OL-ALT", "OL-CASTROL"]
    assert a.found(client, shop, "oel530ll") == ["OL-5W30"]
    assert a.found(client, shop, "m530") == ["OL-5W30"]
    assert a.found(client, shop, chip="inactive") == []
    assert {str(row.article_id) for row in db_session.scalars(select(ArticleLocation))} == {stays["id"]}
    assert _actions(db_session, stays["id"])[-1] == "merge"
    assert _actions(db_session, goes["id"])[-1] == "merged"
    assert _actions(db_session, older["id"])[-1] == "successor_merged"


def test_a_merge_states_the_fact_in_the_outbox(client, db_session, shop):
    stays = a.create(client, shop, "A-1", "Bleibt")
    goes = a.create(client, shop, "A-2", "Geht")

    merged = _merge(client, shop, stays, goes)

    db_session.expire_all()
    (message,) = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == "parts.article.merged")).all()
    assert (message.producer, message.aggregate_type, message.aggregate_id) == ("parts", "article", uuid.UUID(stays["id"]))
    assert message.payload == {
        "articleId": stays["id"],
        "dealershipId": str(shop.dealership_id),
        "number": "A-1",
        "mergedArticleId": goes["id"],
        "mergedNumber": "A-2",
        "version": merged["version"],
    }


def test_a_merge_is_refused_while_the_units_differ_and_for_the_article_itself(client, db_session, shop):
    stays = a.create(client, shop, "A-1", "Bleibt")
    litres = a.create(client, shop, "A-2", "In Litern", unitId=shop.litre)

    refusal = _merge(client, shop, stays, litres, status=409)
    assert refusal["error"]["details"] == {"reason": "parts_article_merge_units_differ", "unit": "Stk", "otherUnit": "l"}
    assert _merge(client, shop, stays, stays, status=422)["error"]["details"]["reason"] == "parts_article_merge_itself"
    # Until one is changed.
    pieces = a.change(client, shop, litres, {"unitId": shop.piece})
    assert _merge(client, shop, stays, pieces)["version"] == stays["version"] + 1


def test_a_merged_article_is_changed_no_more_and_merged_no_more(client, db_session, shop, seat):
    stays = a.create(client, shop, "A-1", "Bleibt")
    goes = a.create(client, shop, "A-2", "Geht", prices=[{"locationId": seat, "entered": "gross", "listPrice": "4.90"}])
    third = a.create(client, shop, "A-3", "Dritter")
    _merge(client, shop, stays, goes)
    gone = a.read(client, shop, goes)

    for refusal in (
        a.change(client, shop, gone, {"name": "Neu"}, status=409),
        a.keep(client, shop, gone, [{"locationId": seat, "storagePlace": "R1"}], status=409),
        _merge(client, shop, third, gone, status=409),
        _merge(client, shop, gone, third, status=409),
    ):
        assert refusal["error"]["details"]["reason"] == "parts_article_merged"
    # It is no successor and no alternative any more.
    assert a.reason(a.change(client, shop, third, {"replacedByArticleId": gone["id"]}, status=422)) == "parts_successor_unknown"
    assert (
        a.reason(a.change(client, shop, third, {"alternativeArticleIds": [gone["id"]]}, status=422))
        == "parts_alternative_unknown"
    )
    # Nor a double of a new article with its manufacturer's pair.
    a.change(client, shop, a.read(client, shop, stays), {"manufacturer": "Bosch", "manufacturerNumber": "X-1"})
    assert a.create(client, shop, "A-9", "Neu", manufacturer="Bosch", manufacturerNumber="X-1", status=409)["error"]["details"][
        "number"
    ] == "A-1"


def test_merged_into_a_merged_one_names_the_last_one_that_stays(client, db_session, shop):
    first = a.create(client, shop, "A-1", "Erster")
    second = a.create(client, shop, "A-2", "Zweiter")
    third = a.create(client, shop, "A-3", "Dritter")
    second = _merge(client, shop, second, first)

    _merge(client, shop, third, second)

    assert a.read(client, shop, first)["mergedInto"]["number"] == "A-3"
    assert a.found(client, shop, "a1") == ["A-3"]
    assert a.found(client, shop) == ["A-3"]


def test_a_merge_takes_both_versions_and_the_right_to_change_articles(client, db_session, shop):
    stays = a.create(client, shop, "A-1", "Bleibt")
    goes = a.create(client, shop, "A-2", "Geht")
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))
    foreign = a.create(client, a.make_shop(client, db_session), "F-1", "Fremd")

    _merge(client, shop, stays, goes, version=stays["version"] + 1, status=409)
    _merge(client, shop, stays, goes, other_version=goes["version"] + 1, status=409)
    _merge(client, shop, stays, goes, headers=desk, status=403)
    _merge(client, shop, stays, foreign, status=404)
    assert a.read(client, shop, goes)["mergedInto"] is None


def test_an_article_in_the_house_takes_no_shelf_in_a_merge(client, db_session, shop, seat):
    in_house = a.create(client, shop, "A-1", "Im Haus", inHouse=True)
    stock = a.create_stock(client, shop, "A-2", "Am Lager", locations=[{"locationId": seat, "storagePlace": "R1"}])

    refusal = _merge(client, shop, in_house, stock, status=422)

    assert refusal["error"]["details"] == {"reason": "parts_in_house_stock_article", "field": "inHouse"}


# --- a supplier's articles (T15) ----------------------------------------------------------------


def test_a_suppliers_articles_are_those_with_his_number_or_preferring_him(client, db_session, shop, seat):
    keller = _supplier(db_session, shop, "Keller AG")
    other = _supplier(db_session, shop, "Andere AG")
    a.create(client, shop, "A-1", "Mit Nummer", supplierNumbers=[{"supplierContactId": keller, "number": "K-1"}])
    a.create_stock(
        client,
        shop,
        "A-2",
        "Bevorzugt",
        locations=[{"locationId": seat, "storagePlace": "R1", "preferredSupplierContactId": keller}],
    )
    a.create(client, shop, "A-3", "Anderer", supplierNumbers=[{"supplierContactId": other, "number": "O-1"}])
    a.create(client, shop, "A-4", "Keiner")

    assert a.found(client, shop, supplierContactId=keller) == ["A-1", "A-2"]
    assert a.found(client, shop, supplierContactId=str(uuid.uuid4())) == []
    assert a.found(client, shop, "a2", supplierContactId=keller) == ["A-2"]

