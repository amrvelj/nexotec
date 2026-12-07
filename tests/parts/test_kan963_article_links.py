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

    linked = a.change(client, shop, bosch, {"addAlternativeIds": [ate["id"], textar["id"], ate["id"]]})

    assert [item["number"] for item in linked["alternatives"]] == ["BB-A-1", "BB-T-1"]
    assert linked["version"] == bosch["version"] + 1
    # Read from the other side; its own version stays, its history says so.
    from_ate = a.read(client, shop, ate)
    assert ([item["number"] for item in from_ate["alternatives"]], from_ate["version"]) == (["BB-B-1"], ate["version"])
    assert _actions(db_session, ate["id"]) == ["create", "alternative_linked"]
    assert len(db_session.scalars(select(ArticleAlternative)).all()) == 2

    # ATE taken away, Textar stays; taking it away again, or adding Textar again, writes nothing.
    fewer = a.change(client, shop, linked, {"removeAlternativeIds": [ate["id"]]})
    assert [item["number"] for item in fewer["alternatives"]] == ["BB-T-1"]
    assert a.read(client, shop, ate)["alternatives"] == []
    assert _actions(db_session, ate["id"])[-1] == "alternative_unlinked"
    assert a.change(client, shop, fewer, {"removeAlternativeIds": [ate["id"]], "addAlternativeIds": [textar["id"]]}) == fewer
    # Named from the other side, the pair is the same one.
    a.change(client, shop, a.read(client, shop, textar), {"addAlternativeIds": [bosch["id"]]})
    assert len(db_session.scalars(select(ArticleAlternative)).all()) == 1


def test_a_save_from_an_older_read_keeps_a_pair_made_since_from_the_other_side(client, db_session, shop):
    """The review of KAN-963 PR 13: a pair made from the other article does not move this one's
    version, so a save sent with a list read before it took the pair away with a 200. A save
    names its changes now, and the pair stays."""

    bosch = a.create(client, shop, "BB-B-1", "Bremsbeläge Bosch")
    ate = a.create(client, shop, "BB-A-1", "Bremsbeläge ATE")
    textar = a.create(client, shop, "BB-T-1", "Bremsbeläge Textar")
    read_before = a.read(client, shop, ate)

    a.change(client, shop, bosch, {"addAlternativeIds": [ate["id"]]})
    # ATE's page, read before that, adds Textar with the version it holds — still the version in force.
    assert a.read(client, shop, ate)["version"] == read_before["version"]
    saved = a.change(client, shop, read_before, {"addAlternativeIds": [textar["id"]]})

    assert sorted(item["number"] for item in saved["alternatives"]) == ["BB-B-1", "BB-T-1"]
    assert [item["number"] for item in a.read(client, shop, bosch)["alternatives"]] == ["BB-A-1"]


def test_an_alternative_is_another_live_article_of_the_betrieb(client, db_session, shop):
    article = a.create(client, shop, "BB-B-1", "Bremsbeläge Bosch")
    other = a.create(client, shop, "BB-A-1", "Bremsbeläge ATE")
    foreign = a.create(client, a.make_shop(client, db_session), "F-1", "Fremd")

    itself = a.change(client, shop, article, {"addAlternativeIds": [other["id"], article["id"]]}, status=422)
    assert itself["error"]["details"] == {"reason": "parts_alternative_itself", "field": "addAlternativeIds.1"}
    unknown = a.change(client, shop, article, {"addAlternativeIds": [foreign["id"]]}, status=422)
    assert unknown["error"]["details"] == {"reason": "parts_alternative_unknown", "field": "addAlternativeIds.0"}
    both = a.change(
        client, shop, article, {"addAlternativeIds": [other["id"]], "removeAlternativeIds": [other["id"]]}, status=422
    )
    assert both["error"]["details"] == {"reason": "parts_alternative_add_and_remove", "field": "removeAlternativeIds.0"}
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
    goes = a.change(client, shop, goes, {"addAlternativeIds": [alternative["id"]]})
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
        a.reason(a.change(client, shop, third, {"addAlternativeIds": [gone["id"]]}, status=422))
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
    assert _actions(db_session, first["id"])[-1] == "merged_into_moved"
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



# --- the review of PR 10 ------------------------------------------------------------------------


def test_a_merge_carries_the_others_successor_and_never_closes_a_circle(client, db_session, shop):
    stays = a.create(client, shop, "S-1", "Bleibt")
    goes = a.create(client, shop, "M-1", "Geht")
    newer = a.create(client, shop, "Y-1", "Neuer")
    goes = a.change(client, shop, goes, {"replacedByArticleId": newer["id"]})

    merged = _merge(client, shop, stays, goes)

    # The one that stays had no successor: the other's becomes its.
    assert merged["replacedBy"]["number"] == "Y-1"


def test_an_article_the_merged_one_replaced_does_not_close_a_circle_with_the_one_that_stays(client, db_session, shop):
    """S is replaced by X, X by M; M goes into S. X would be replaced by S, and S by X: X's link
    goes — the one that stays keeps its own (ruling 205) — with a version and an audit entry."""

    stays = a.create(client, shop, "S-1", "Bleibt")
    x = a.create(client, shop, "X-1", "Dazwischen")
    goes = a.create(client, shop, "M-1", "Geht")
    stays = a.change(client, shop, stays, {"replacedByArticleId": x["id"]})
    x = a.change(client, shop, x, {"replacedByArticleId": goes["id"]})

    merged = _merge(client, shop, stays, goes)

    after = a.read(client, shop, x)
    assert (merged["replacedBy"]["number"], after["replacedBy"], after["version"]) == ("X-1", None, x["version"] + 1)
    assert _actions(db_session, x["id"])[-1] == "successor_merged"


def test_the_others_successor_is_not_carried_when_it_leads_back(client, db_session, shop):
    stays = a.create(client, shop, "S-1", "Bleibt")
    goes = a.create(client, shop, "M-1", "Geht")
    y = a.create(client, shop, "Y-1", "Weiter")
    y = a.change(client, shop, y, {"replacedByArticleId": stays["id"]})
    goes = a.change(client, shop, goes, {"replacedByArticleId": y["id"]})

    merged = _merge(client, shop, stays, goes)

    assert merged["replacedBy"] is None
    assert a.read(client, shop, y)["replacedBy"]["number"] == "S-1"


def test_without_the_module_parts_a_merge_that_would_move_a_shelf_is_refused(client, db_session):
    """ADR-258: moving shelf rows is shelf work, which the switch «Parts» licenses."""

    from app.parts.services import articles as service
    from app.parts.services.article_shelf import ShelfChange
    from tests.token_support import dealer_group_of

    shop = a.make_shop(client, db_session)  # Aftersales only
    a.setting(db_session, shop, "parts.prices_entered", "gross")
    stays = a.create(client, shop, "S-1", "Bleibt")
    # Kept on a shelf while the Betrieb still had the module: the row stays stored.
    kept = service.create_article(
        db_session,
        dealership_id=shop.dealership_id,
        group_id=dealer_group_of(shop.dealership_id),
        actor_id=None,
        values={"number": "M-1", "name": "Geht", "article_group_id": uuid.UUID(shop.group), "unit_id": uuid.UUID(shop.piece)},
        shelf=[ShelfChange(location_id=uuid.UUID(a.seat(db_session, shop)), fields={"storage_place": "R1"})],
    )
    db_session.commit()
    goes = a.read(client, shop, {"id": str(kept.id)})

    refusal = _merge(client, shop, stays, goes, status=409)

    assert refusal["error"]["details"] == {"reason": "parts_article_merge_needs_parts"}
    # Without a shelf to move, the merge needs no module.
    plain = a.create(client, shop, "M-2", "Ohne Lager")
    assert _merge(client, shop, stays, plain)["version"] == stays["version"] + 1


def test_after_a_merge_the_double_and_the_taken_number_name_the_one_that_stays(client, db_session, shop):
    stays = a.create(client, shop, "S-1", "Bleibt")
    goes = a.create(client, shop, "M-1", "Geht", manufacturer="Motul", manufacturerNumber="M-530")
    _merge(client, shop, stays, goes)

    double = a.create(client, shop, "N-1", "Neu", manufacturer="Motul", manufacturerNumber="M-530", status=409)
    assert (double["error"]["details"]["reason"], double["error"]["details"]["articleId"]) == ("parts_article_double", stays["id"])
    taken = a.create(client, shop, "M-1", "Neu", status=409)
    assert (taken["error"]["details"]["reason"], taken["error"]["details"]["articleId"]) == (
        "parts_article_number_taken",
        stays["id"],
    )


def _history(client, shop, article, *, headers=None, status=200):
    response = client.get(f"{shop.url}/{article['id']}/price-history", headers=headers or shop.boss)
    assert response.status_code == status, response.text
    return response.json()


def test_the_price_history_holds_the_merged_articles_rows_and_hides_purchase_prices_without_the_right(
    client, db_session, shop, seat, monkeypatch
):
    from app.core import permissions

    stays = a.create(client, shop, "S-1", "Bleibt", prices=[{"locationId": seat, "entered": "gross", "listPrice": "12.00"}])
    goes = a.create(
        client, shop, "M-1", "Geht", prices=[{"locationId": seat, "entered": "gross", "listPrice": "9.00", "purchasePrice": "5"}]
    )
    _merge(client, shop, stays, goes)

    rows = _history(client, shop, stays)
    assert sorted((row["kind"], row["amount"], row["fromArticleNumber"]) for row in rows) == [
        ("list", "12.0000", None),
        ("list", "9.0000", "M-1"),
        ("purchase", "5.0000", "M-1"),
    ]
    desk = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.AFTERSALES}))
    row = permissions.CAPABILITY_MATRIX["parts_purchase_prices"]
    monkeypatch.setitem(
        permissions.CAPABILITY_MATRIX,
        "parts_purchase_prices",
        permissions.Capability(read_roles=row.read_roles - {AccessRole.AFTERSALES}, write_roles=row.write_roles),
    )
    assert {item["kind"] for item in _history(client, shop, stays, headers=desk)} == {"list"}
    technician = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.TECHNICIAN}))
    _history(client, shop, stays, headers=technician, status=403)
    # Another Betrieb's article is not found (rule 7).
    foreign = a.create(client, a.make_shop(client, db_session), "F-1", "Fremd")
    _history(client, shop, foreign, status=404)


def test_a_merge_tells_the_third_articles_whose_alternative_moved(client, db_session, shop):
    stays = a.create(client, shop, "S-1", "Bleibt")
    goes = a.create(client, shop, "M-1", "Geht")
    third = a.create(client, shop, "T-1", "Dritter")
    a.change(client, shop, goes, {"addAlternativeIds": [third["id"]]})

    _merge(client, shop, stays, a.read(client, shop, goes))

    assert _actions(db_session, third["id"])[-2:] == ["alternative_unlinked", "alternative_linked"]
    assert [item["number"] for item in a.read(client, shop, third)["alternatives"]] == ["S-1"]


def test_a_supplier_moved_away_between_the_first_read_and_the_lock_asks_for_the_merge_again(
    client, db_session, shop, monkeypatch
):
    """ADR-267 (r): the merge never takes a contact lock out of order; a contact merge that moved
    one of the numbers in between is answered 409, and nothing is merged."""

    from app.parts.services import article_merge

    stays = a.create(client, shop, "S-1", "Bleibt")
    goes = a.create(client, shop, "M-1", "Geht")
    reads = iter([set(), {uuid.uuid4()}])
    monkeypatch.setattr(article_merge, "_moving_contacts", lambda db, article_id: next(reads))

    refusal = _merge(client, shop, stays, goes, status=409)

    assert refusal["error"]["details"] == {"reason": "parts_article_merge_retry"}
    assert a.read(client, shop, goes)["mergedInto"] is None
