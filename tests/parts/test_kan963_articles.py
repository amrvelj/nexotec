"""KAN-963: the article (slice 2, section 3.1; ADR-261, ADR-267 (6)) — a new article and what
refuses it, the number compared without case, dashes and spaces (decision 204), the double
(decision 94, check 102), the purchase unit (decisions 135, 210; check 107 at the rule), «in
the house» (ruling 192), «new, not checked» (decision 122), inactive, a supplier's numbers,
who may read and write (section 3.19, rulings 198 and 204), a unit or group in use, and a
contact merge."""

import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.parts import consumers
from app.parts.api import master_data as master_data_api
from app.parts.models.article import Article, ArticleSupplierNumber, fold_number
from app.parts.models.supplier import Supplier
from app.parts.services import articles
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from tests import parts_support as p
from tests.identity_support import create_dealership
from tests.parts import article_support as a
from tests.parts.test_kan963_suppliers import _merged, _take_role_away
from tests.platform_tenant_support import ensure_platform_tenant
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    return a.make_shop(client, db_session)


def _audits(db_session, article_id) -> list[str]:
    return list(
        db_session.scalars(
            select(AuditEvent.action)
            .where(AuditEvent.entity_type == "parts_article", AuditEvent.entity_id == uuid.UUID(str(article_id)))
            .order_by(AuditEvent.id)
        )
    )


def _supplier(db_session, shop, name="Teile Muster AG", **kwargs) -> str:
    contact_id = supplier_contact(db_session, tenant_id=shop.dealership_id, name=name, business=True, **kwargs)
    db_session.commit()
    return str(contact_id)


# --- a new article ----------------------------------------------------------------------------


def test_a_new_article_is_active_without_stock_keeping_and_carries_what_was_typed(client, db_session, shop):
    article = a.create(
        client, shop, "  BB-V-1182 ", "Bremsbeläge  vorne (Satz)", manufacturer="Bosch", manufacturerNumber="0 986 494 104"
    )

    assert article == {
        "id": article["id"],
        "number": "BB-V-1182",
        "name": "Bremsbeläge vorne (Satz)",
        "articleGroupId": shop.group,
        "articleGroupName": "Bremsen",
        "unitId": shop.piece,
        "unitName": "Stk",
        "unitTakesDecimals": False,
        "kind": "without_stock",
        "manufacturer": "Bosch",
        "manufacturerNumber": "0 986 494 104",
        "isActive": True,
        "isUnchecked": False,
        "inHouse": False,
        "purchaseUnitName": None,
        "purchaseUnitContent": None,
        "supplierNumbers": [],
        "isListPriceOld": False,
        "locations": [],
        "replacedByNumber": None,
        "replacedBy": None,
        "alternatives": [],
        "mergedInto": None,
        "version": 1,
        "createdAt": article["createdAt"],
        "updatedAt": article["updatedAt"],
    }
    assert client.get(f"{shop.url}/{article['id']}", headers=shop.boss).json() == article
    assert _audits(db_session, article["id"]) == ["create"]


@pytest.mark.parametrize("missing", ["number", "name", "articleGroupId", "unitId"])
def test_an_article_needs_its_number_name_group_and_unit(client, shop, missing):
    """Section 5: without an article group no article. The request names group and unit: the
    dialog proposes the Betrieb's default group (rulings 213, 219), the API fills in neither."""

    body = a.body(shop)
    del body[missing]

    assert client.post(shop.url, json=body, headers=shop.boss).status_code == 422
    assert a.found(client, shop) == []


@pytest.mark.parametrize(("field", "value"), [("number", "   "), ("name", " ")])
def test_a_blank_number_or_name_is_refused_with_its_field(client, shop, field, value):
    refusal = a.create(client, shop, status=422, **{field: value})

    assert (a.reason(refusal), refusal["error"]["details"]["field"]) == ("parts_article_field_required", field)


def test_a_number_of_dashes_alone_is_no_number(client, shop):
    assert a.reason(a.create(client, shop, "- – -", status=422)) == "parts_article_number_blank"


def test_a_group_or_unit_of_another_betrieb_is_not_one_of_this_business(client, db_session, shop):
    other = a.make_shop(client, db_session, p.betrieb(client, db_session))

    refusal = a.create(client, shop, articleGroupId=other.group, status=422)
    assert (a.reason(refusal), refusal["error"]["details"]["field"]) == ("parts_article_group_unknown", "articleGroupId")
    refusal = a.create(client, shop, unitId=other.piece, status=422)
    assert (a.reason(refusal), refusal["error"]["details"]["field"]) == ("parts_unit_unknown", "unitId")


def test_an_unknown_field_is_refused_never_dropped(client, shop):
    assert client.post(shop.url, json={**a.body(shop), "isUnchecked": True}, headers=shop.boss).status_code == 422
    assert client.post(shop.url, json={**a.body(shop), "kind": "stock"}, headers=shop.boss).status_code == 422


# --- our number (decision 204) ----------------------------------------------------------------


@pytest.mark.parametrize("again", ["bb-v-1182", "BBV1182", "BB V 1182", "bb–v—1182", " Bb-V 11-82 "])
def test_a_number_stands_once_per_betrieb_compared_without_case_dashes_and_spaces(client, shop, again):
    first = a.create(client, shop, "BB-V-1182")

    refusal = a.create(client, shop, again, "Etwas anderes", status=409)

    assert refusal["error"]["details"] == {
        "reason": "parts_article_number_taken",
        "field": "number",
        "articleId": first["id"],
        "number": "BB-V-1182",
    }


@pytest.mark.parametrize("other", ["BB-V-1183", "BB.V.1182", "BB/V/1182", "BB_V_1182"])
def test_a_dot_a_slash_and_an_underscore_tell_two_numbers_apart(client, shop, other):
    """Decision 204 names case, dashes and spaces — nothing else is taken out of a number."""

    a.create(client, shop, "BB-V-1182")

    assert a.create(client, shop, other, "Etwas anderes")["number"] == other


def test_another_betrieb_uses_the_same_number(client, db_session, shop):
    a.create(client, shop, "BB-V-1182")
    other = a.make_shop(client, db_session, p.betrieb(client, db_session))

    assert a.create(client, other, "BB-V-1182")["version"] == 1


def test_a_number_changed_to_one_in_use_is_refused_and_to_its_own_spelling_is_not(client, shop):
    a.create(client, shop, "BB-V-1182")
    article = a.create(client, shop, "BS-V-3340", "Bremsscheibe vorne")

    assert a.reason(a.change(client, shop, article, {"number": "bbv 1182"}, status=409)) == "parts_article_number_taken"
    assert a.change(client, shop, article, {"number": "bs v 3340"})["number"] == "bs v 3340"


def test_the_key_follows_the_number(client, db_session, shop):
    article = a.create(client, shop, "BB-V-1182")
    a.change(client, shop, article, {"number": "FI-ÖL 22.41"})

    row = db_session.get(Article, uuid.UUID(article["id"]))
    assert (row.number, row.number_key) == ("FI-ÖL 22.41", fold_number("FI-ÖL 22.41")) == ("FI-ÖL 22.41", "fiöl22.41")


# --- the double (decision 94; check 102) ------------------------------------------------------


def test_a_second_article_of_the_same_manufacturer_and_number_warns_before_it_is_saved(client, shop):
    """Check 102. A warning, never a rule: confirmed, both exist."""

    first = a.create(client, shop, "BB-V-1182", manufacturer="Bosch", manufacturerNumber="0 986 494 104")
    twin = {"manufacturer": "BOSCH", "manufacturerNumber": "0986-494-104"}

    refusal = a.create(client, shop, "BB-V-NEU", "Bremsbeläge", status=409, **twin)

    assert refusal["error"]["details"] == {
        "reason": "parts_article_double",
        "articleId": first["id"],
        "number": "BB-V-1182",
        "name": "Bremsbeläge vorne (Satz)",
    }
    assert a.found(client, shop) == ["BB-V-1182"]
    assert a.create(client, shop, "BB-V-NEU", "Bremsbeläge", confirmDouble=True, **twin)["version"] == 1
    assert a.found(client, shop) == ["BB-V-1182", "BB-V-NEU"]


@pytest.mark.parametrize(
    "other",
    [
        {"manufacturer": "ATE", "manufacturerNumber": "0 986 494 104"},
        {"manufacturer": "Bosch", "manufacturerNumber": "0 986 494 105"},
        {"manufacturerNumber": "0 986 494 104"},
        {"manufacturer": "Bosch"},
        {},
    ],
)
def test_another_manufacturer_another_number_or_half_a_pair_is_no_double(client, shop, other):
    a.create(client, shop, "BB-V-1182", manufacturer="Bosch", manufacturerNumber="0 986 494 104")

    assert a.create(client, shop, "BB-V-NEU", "Bremsbeläge", **other)["version"] == 1


def test_a_change_that_makes_a_double_warns_and_a_change_of_something_else_does_not(client, shop):
    a.create(client, shop, "BB-V-1182", manufacturer="Bosch", manufacturerNumber="0 986 494 104")
    article = a.create(client, shop, "BB-V-NEU", "Bremsbeläge", manufacturer="Bosch")

    refusal = a.change(client, shop, article, {"manufacturerNumber": "0986494104"}, status=409)
    assert a.reason(refusal) == "parts_article_double"
    article = a.change(client, shop, article, {"manufacturerNumber": "0986494104", "confirmDouble": True})
    assert article["version"] == 2
    # It is a double now, and was confirmed: renaming it asks nothing again.
    assert a.change(client, shop, article, {"name": "Bremsbeläge vorne"})["version"] == 3


# --- changing an article ----------------------------------------------------------------------


def test_a_change_saves_the_fields_named_and_a_blank_clears_an_optional_one(client, db_session, shop):
    article = a.create(client, shop, manufacturer="Bosch", manufacturerNumber="0 986 494 104")

    changed = a.change(client, shop, article, {"name": "Bremsbeläge hinten", "manufacturer": " ", "unitId": shop.litre})

    assert changed == {
        **article,
        "name": "Bremsbeläge hinten",
        "manufacturer": None,
        "unitId": shop.litre,
        "unitName": "l",
        "unitTakesDecimals": True,
        "version": 2,
        "updatedAt": changed["updatedAt"],
    }
    assert a.change(client, shop, changed, {"manufacturerNumber": None})["manufacturerNumber"] is None
    assert _audits(db_session, article["id"]) == ["create", "update", "update"]


@pytest.mark.parametrize("field", ["number", "name", "articleGroupId", "unitId"])
def test_a_required_field_cannot_be_emptied(client, shop, field):
    article = a.create(client, shop)

    refusal = a.change(client, shop, article, {field: None}, status=422)

    assert (a.reason(refusal), refusal["error"]["details"]["field"]) == ("parts_article_field_required", field)


def test_a_save_that_changes_nothing_writes_nothing(client, db_session, shop):
    article = a.create(client, shop, purchaseUnitName="Karton", purchaseUnitContent="10")
    same = {"name": article["name"], "number": " BB-V-1182", "purchaseUnitContent": "10.000", "isActive": True, "inHouse": None}

    assert a.change(client, shop, article, same) == article
    assert _audits(db_session, article["id"]) == ["create"]


def test_a_change_needs_the_version_it_read(client, shop):
    article = a.create(client, shop)
    a.change(client, shop, article, {"name": "Neu"})

    stale = a.change(client, shop, article, {"name": "Noch neuer"}, status=409)
    assert stale["error"]["details"] == {"ifMatchVersion": 1, "currentVersion": 2}
    missing = client.patch(f"{shop.url}/{article['id']}", json={"name": "x"}, headers=shop.boss)
    assert missing.status_code == 400


def test_an_article_nobody_has_and_another_betriebs_article_are_404(client, db_session, shop):
    other = a.make_shop(client, db_session, p.betrieb(client, db_session))
    theirs = a.create(client, other)

    assert client.get(f"{shop.url}/{uuid.uuid4()}", headers=shop.boss).status_code == 404
    assert client.get(f"{shop.url}/{theirs['id']}", headers=shop.boss).status_code == 404
    a.change(client, shop, theirs, {"name": "x"}, status=404)
    # Another Betrieb's path is 404 (rule 7).
    assert client.get(other.url, headers=shop.boss).status_code == 404
    assert client.get(f"{other.url}/{theirs['id']}", headers=shop.boss).status_code == 404
    assert client.post(other.url, json=a.body(other, "X-1"), headers=shop.boss).status_code == 404


def test_the_platform_tenant_has_no_articles(client, db_session, monkeypatch):
    """Nexotec's own tenant is no dealer: every article route answers 404 from the guard — also
    if it were ever given the module, so the module gate is not what refuses here."""

    platform_id = uuid.UUID(ensure_platform_tenant(client))
    db_session.add(ModuleEntitlement(dealership_id=platform_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    staff = p.headers(client, db_session, platform_id, manager=True, user={"id": str(uuid.uuid4())})
    url = f"{p.base(platform_id)}/articles"
    new = {"number": "X-1", "name": "x", "articleGroupId": str(uuid.uuid4()), "unitId": str(uuid.uuid4())}

    def answers() -> dict[str, int]:
        return {
            "grid schema": client.get(f"{url}/grid-schema", headers=staff).status_code,
            "list": client.get(url, headers=staff).status_code,
            "new": client.post(url, json=new, headers=staff).status_code,
            "one": client.get(f"{url}/{uuid.uuid4()}", headers=staff).status_code,
            "change": client.patch(
                f"{url}/{uuid.uuid4()}", json={"name": "y"}, headers={**staff, "If-Match": "1"}
            ).status_code,
        }

    assert answers() == dict.fromkeys(("grid schema", "list", "new", "one", "change"), 404)
    assert db_session.scalar(select(Article.id).where(Article.tenant_id == platform_id)) is None

    # The control: the same token passes every other check — only the guard stood in the way.
    # (An unknown group is 422 and an unknown article 404 behind it.)
    monkeypatch.setattr(master_data_api, "is_platform_dealership", lambda *_: False)
    assert answers() == {"grid schema": 200, "list": 200, "new": 422, "one": 404, "change": 404}


# --- inactive, «in the house», «new, not checked» -----------------------------------------------


def test_an_article_set_inactive_keeps_everything_and_comes_back(client, shop):
    article = a.create(client, shop, manufacturer="Bosch")

    inactive = a.change(client, shop, article, {"isActive": False})

    assert inactive == {**article, "isActive": False, "version": 2, "updatedAt": inactive["updatedAt"]}
    assert a.found(client, shop, chip="inactive") == ["BB-V-1182"]
    assert a.change(client, shop, inactive, {"isActive": True})["isActive"] is True
    assert a.found(client, shop, chip="inactive") == []


def test_the_tick_in_the_house_is_kept_and_the_table_refuses_it_on_a_stock_article(client, db_session, shop):
    """Ruling 192: a tick on an article without stock keeping; a stock article cannot carry it."""

    article = a.create(client, shop, inHouse=True)
    assert article["inHouse"] is True and article["kind"] == "without_stock"

    with pytest.raises(IntegrityError):
        db_session.execute(update(Article).where(Article.id == uuid.UUID(article["id"])).values(kind="stock"))
    db_session.rollback()
    assert a.change(client, shop, article, {"inHouse": False})["inHouse"] is False


def test_new_not_checked_is_set_by_whoever_creates_on_demand_and_taken_away_once(client, db_session, shop):
    """Decision 122. The order creates on demand (KAN-1006) through the service's flag; nobody
    sets the mark over the API, and whoever may change articles takes it away."""

    row = articles.create_article(
        db_session,
        dealership_id=shop.dealership_id,
        group_id=dealer_group_of(shop.dealership_id),
        actor_id=None,
        values={"number": "LIEF-771", "name": "Stossdämpfer", "article_group_id": uuid.UUID(shop.group), "unit_id": uuid.UUID(shop.piece)},
        unchecked=True,
    )
    db_session.commit()
    article = client.get(f"{shop.url}/{row.id}", headers=shop.boss).json()
    assert (article["isUnchecked"], article["isActive"], article["kind"]) == (True, True, "without_stock")
    assert a.found(client, shop, chip="unchecked") == ["LIEF-771"]

    assert client.patch(
        f"{shop.url}/{row.id}", json={"isUnchecked": False}, headers={**shop.boss, "If-Match": "1"}
    ).status_code == 422
    checked = a.change(client, shop, article, {"checked": True})

    assert (checked["isUnchecked"], checked["version"]) == (False, 2)
    assert a.found(client, shop, chip="unchecked") == []
    # Taken away once: saying it again changes nothing.
    assert a.change(client, shop, checked, {"checked": True})["version"] == 2


# --- the purchase unit (decisions 135, 210) ---------------------------------------------------


def test_a_purchase_unit_is_a_name_and_its_content_in_stock_units(client, shop):
    article = a.create(client, shop, "KL-CLIP", "Clip", purchaseUnitName=" Beutel ", purchaseUnitContent="10")
    assert (article["purchaseUnitName"], article["purchaseUnitContent"]) == ("Beutel", "10.000")

    oil = a.create(client, shop, "OEL-5W30", "Motoröl 5W-30", unitId=shop.litre, purchaseUnitName="Fass", purchaseUnitContent="208.5")
    assert oil["purchaseUnitContent"] == "208.500"

    cleared = a.change(client, shop, article, {"purchaseUnitName": None, "purchaseUnitContent": None})
    assert (cleared["purchaseUnitName"], cleared["purchaseUnitContent"]) == (None, None)


@pytest.mark.parametrize(
    ("pack", "reason", "field"),
    [
        ({"purchaseUnitName": "Beutel"}, "parts_purchase_unit_incomplete", "purchaseUnitContent"),
        ({"purchaseUnitContent": "10"}, "parts_purchase_unit_incomplete", "purchaseUnitName"),
        # A pack is more than one unit.
        ({"purchaseUnitName": "Beutel", "purchaseUnitContent": "1"}, "parts_purchase_unit_content_not_above_one", "purchaseUnitContent"),
        # Check 107 at the rule: a unit without decimals refuses 1.5; a quantity of 0 is refused.
        ({"purchaseUnitName": "Beutel", "purchaseUnitContent": "1.5"}, "parts_quantity_not_whole", "purchaseUnitContent"),
        ({"purchaseUnitName": "Beutel", "purchaseUnitContent": "0"}, "parts_quantity_not_above_zero", "purchaseUnitContent"),
        ({"purchaseUnitName": "Beutel", "purchaseUnitContent": "-3"}, "parts_quantity_not_above_zero", "purchaseUnitContent"),
    ],
)
def test_a_purchase_unit_that_cannot_be_meant_is_refused_with_its_reason(client, shop, pack, reason, field):
    refusal = a.create(client, shop, status=422, **pack)

    assert (a.reason(refusal), refusal["error"]["details"]["field"]) == (reason, field)
    assert a.found(client, shop) == []


def test_a_content_of_more_than_three_decimals_is_refused(client, shop):
    assert a.create(client, shop, unitId=shop.litre, purchaseUnitName="Fass", purchaseUnitContent="2.0005", status=422)


def test_a_unit_without_decimals_refuses_a_pack_of_a_fraction_also_when_only_the_unit_changes(client, shop):
    oil = a.create(client, shop, "OEL-5W30", "Motoröl", unitId=shop.litre, purchaseUnitName="Kanne", purchaseUnitContent="4.5")

    assert a.reason(a.change(client, shop, oil, {"unitId": shop.piece}, status=422)) == "parts_quantity_not_whole"


# --- a supplier's numbers ---------------------------------------------------------------------


def test_an_article_carries_one_number_per_supplier_and_the_supplier_gets_his_parts_row(client, db_session, shop):
    keller, muster = _supplier(db_session, shop, "Teile Keller AG"), _supplier(db_session, shop, "Teile Muster AG")

    article = a.create(
        client,
        shop,
        supplierNumbers=[
            {"supplierContactId": muster, "number": " M 4471 "},
            {"supplierContactId": keller, "number": "K-99.120"},
        ],
    )

    assert article["supplierNumbers"] == [
        {"supplierContactId": keller, "supplierName": "Teile Keller AG", "number": "K-99.120"},
        {"supplierContactId": muster, "supplierName": "Teile Muster AG", "number": "M 4471"},
    ]
    # Parts' own row for each supplier came into being with the number (ADR-267 (1)).
    rows = db_session.scalars(select(Supplier).where(Supplier.tenant_id == shop.dealership_id)).all()
    assert sorted(str(row.contact_id) for row in rows) == sorted([keller, muster])
    listed = client.get(f"{p.base(shop.dealership_id)}/suppliers/{keller}", headers=shop.boss).json()
    assert (listed["version"], listed["accountNumber"]) == (1, None)


def test_a_change_names_the_whole_list_of_numbers_and_leaves_it_alone_when_it_names_none(client, db_session, shop):
    keller, muster, dritte = (_supplier(db_session, shop, name) for name in ("Teile Keller AG", "Teile Muster AG", "Dritte AG"))
    article = a.create(
        client,
        shop,
        supplierNumbers=[{"supplierContactId": keller, "number": "K-1"}, {"supplierContactId": muster, "number": "M-1"}],
    )

    renamed = a.change(client, shop, article, {"name": "Bremsbeläge"})
    assert renamed["supplierNumbers"] == article["supplierNumbers"]

    changed = a.change(
        client,
        shop,
        renamed,
        {"supplierNumbers": [{"supplierContactId": keller, "number": "K-2"}, {"supplierContactId": dritte, "number": "D-1"}]},
    )

    assert [(n["supplierName"], n["number"]) for n in changed["supplierNumbers"]] == [("Dritte AG", "D-1"), ("Teile Keller AG", "K-2")]
    assert changed["version"] == 3
    assert a.change(client, shop, changed, {"supplierNumbers": []})["supplierNumbers"] == []
    assert db_session.scalars(select(ArticleSupplierNumber)).all() == []
    # The suppliers keep their rows: only the numbers went.
    assert len(db_session.scalars(select(Supplier)).all()) == 3


def test_the_numbers_as_they_stand_sent_again_change_nothing(client, db_session, shop):
    keller = _supplier(db_session, shop, "Teile Keller AG")
    article = a.create(client, shop, supplierNumbers=[{"supplierContactId": keller, "number": "K-1"}])

    assert a.change(client, shop, article, {"supplierNumbers": [{"supplierContactId": keller, "number": " K-1 "}]}) == article
    assert _audits(db_session, article["id"]) == ["create"]


def test_a_supplier_is_a_business_holding_the_role_and_a_contact_of_the_group(client, db_session, shop):
    person = str(supplier_contact(db_session, tenant_id=shop.dealership_id, name="Hans Muster"))
    customer = str(supplier_contact(db_session, tenant_id=shop.dealership_id, name="Garage Kunde AG", business=True, roles=("customer",)))
    foreign = str(supplier_contact(db_session, tenant_id=uuid.UUID(create_dealership(client)), name="Fremd AG", business=True))
    db_session.commit()

    def refused(contact_id, status):
        return a.create(client, shop, supplierNumbers=[{"supplierContactId": contact_id, "number": "1"}], status=status)

    assert a.reason(refused(person, 409)) == "parts_supplier_business_required"
    assert a.reason(refused(customer, 409)) == "parts_supplier_role_required"
    for contact_id in (foreign, str(uuid.uuid4())):
        refusal = refused(contact_id, 422)
        assert refusal["error"]["details"] == {
            "reason": "parts_article_supplier_unknown",
            "field": "supplierNumbers.0.supplierContactId",
        }
    assert a.found(client, shop) == []
    assert db_session.scalars(select(Supplier)).all() == []


def test_one_number_per_supplier_and_none_blank(client, db_session, shop):
    keller = _supplier(db_session, shop, "Teile Keller AG")

    twice = a.create(
        client,
        shop,
        supplierNumbers=[{"supplierContactId": keller, "number": "K-1"}, {"supplierContactId": keller, "number": "K-2"}],
        status=422,
    )
    assert twice["error"]["details"] == {"reason": "parts_supplier_number_twice", "field": "supplierNumbers.1.supplierContactId"}
    blank = a.create(client, shop, supplierNumbers=[{"supplierContactId": keller, "number": "  "}], status=422)
    assert blank["error"]["details"] == {"reason": "parts_supplier_number_blank", "field": "supplierNumbers.0.number"}


def test_a_supplier_who_lost_the_role_keeps_his_number_and_is_named_by_no_new_one(client, db_session, shop):
    """ADR-267 (1): a number that stands is not asked about again; nothing new names him."""

    keller = _supplier(db_session, shop, "Teile Keller AG")
    article = a.create(client, shop, supplierNumbers=[{"supplierContactId": keller, "number": "K-1"}])
    _take_role_away(db_session, uuid.UUID(keller))

    kept = a.change(client, shop, article, {"name": "Bremsbeläge", "supplierNumbers": [{"supplierContactId": keller, "number": "K-1"}]})
    assert kept["supplierNumbers"] == article["supplierNumbers"]
    corrected = a.change(client, shop, kept, {"supplierNumbers": [{"supplierContactId": keller, "number": "K-1b"}]})
    assert corrected["supplierNumbers"][0]["number"] == "K-1b"
    refusal = a.create(client, shop, "X-2", "Neu", supplierNumbers=[{"supplierContactId": keller, "number": "K-2"}], status=409)
    assert a.reason(refusal) == "parts_supplier_role_required"


# --- who reads and who writes (section 3.19; rulings 198, 204) --------------------------------


@pytest.mark.parametrize("roles", [{AccessRole.AFTERSALES}, {AccessRole.AUDITOR}])
def test_the_desk_and_the_auditor_read_and_do_not_write(client, db_session, shop, roles):
    article = a.create(client, shop)
    reader = p.headers(client, db_session, shop.dealership_id, roles=frozenset(roles))

    assert a.found(client, shop, headers=reader) == ["BB-V-1182"]
    assert client.get(f"{shop.url}/{article['id']}", headers=reader).status_code == 200
    assert client.get(f"{shop.url}/grid-schema", headers=reader).status_code == 200
    a.create(client, shop, "X-1", headers=reader, status=403)
    a.change(client, shop, article, {"name": "x"}, headers=reader, status=403)


def test_the_role_parts_changes_articles_as_the_manager_does(client, db_session, shop):
    store = p.headers(client, db_session, shop.dealership_id, roles=frozenset({AccessRole.PARTS}))

    article = a.create(client, shop, headers=store)

    assert a.change(client, shop, article, {"name": "Bremsbeläge"}, headers=store)["version"] == 2


# Finanzen is not among them: it reads Werkstatt in full, with prices (KAN-872, Anto 24.12.2026).
@pytest.mark.parametrize("roles", [{AccessRole.TECHNICIAN}, {AccessRole.SALES}, {AccessRole.INVENTORY}])
def test_the_technician_and_the_other_roles_read_no_article(client, db_session, shop, roles):
    article = a.create(client, shop)
    other = p.headers(client, db_session, shop.dealership_id, roles=frozenset(roles))

    assert client.get(shop.url, headers=other).status_code == 403
    assert client.get(f"{shop.url}/{article['id']}", headers=other).status_code == 403
    assert client.get(f"{shop.url}/grid-schema", headers=other).status_code == 403
    a.create(client, shop, "X-1", headers=other, status=403)
    a.change(client, shop, article, {"name": "x"}, headers=other, status=403)


def test_without_aftersales_every_route_is_404_also_with_the_switch_parts(client, db_session):
    """ADR-258: the article belongs to every Betrieb with Aftersales; the switch alone opens nothing."""

    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.SALES, ModuleCode.PARTS))
    boss = p.headers(client, db_session, dealership_id, manager=True)
    url = f"{p.base(dealership_id)}/articles"

    assert client.get(url, headers=boss).status_code == 404
    assert client.get(f"{url}/grid-schema", headers=boss).status_code == 404
    assert client.get(f"{url}/{uuid.uuid4()}", headers=boss).status_code == 404
    assert client.post(url, json={"number": "1", "name": "x", "articleGroupId": str(uuid.uuid4()), "unitId": str(uuid.uuid4())}, headers=boss).status_code == 404
    assert client.patch(f"{url}/{uuid.uuid4()}", json={}, headers={**boss, "If-Match": "1"}).status_code == 404


# --- a unit or an article group in use --------------------------------------------------------


@pytest.mark.parametrize(("path", "field", "name"), [("units", "unitId", "Satz"), ("article-groups", "articleGroupId", "Filter")])
def test_a_unit_or_group_an_article_names_is_not_deleted(client, shop, path, field, name):
    base = f"{p.base(shop.dealership_id)}/{path}"
    used = shop.piece if path == "units" else shop.group
    spare = a.unit(client, shop.dealership_id, shop.boss, name) if path == "units" else a.group(client, shop.dealership_id, shop.boss, name)
    article = a.create(client, shop)

    refusal = client.delete(f"{base}/{used}", headers={**shop.boss, "If-Match": "1"})

    assert (refusal.status_code, a.reason(refusal.json())) == (409, "parts_list_entry_in_use")
    assert client.delete(f"{base}/{spare}", headers={**shop.boss, "If-Match": "1"}).status_code == 204
    # Once no article names it, it goes.
    other = a.unit(client, shop.dealership_id, shop.boss, "Paar") if path == "units" else a.group(client, shop.dealership_id, shop.boss, "Übrige")
    a.change(client, shop, article, {field: other})
    version = "1"
    if path == "article-groups":
        # The shop's group is the Betrieb's first and so its default (rulings 213, 219): it goes
        # only once another group is the default.
        moved = client.post(f"{base}/{other}/default", headers={**shop.boss, "If-Match": "1"})
        assert moved.status_code == 200, moved.text
        version = "2"
    assert client.delete(f"{base}/{used}", headers={**shop.boss, "If-Match": version}).status_code == 204


# --- a contact merge --------------------------------------------------------------------------


def _numbers(client, shop, article) -> list[tuple[str, str]]:
    read = client.get(f"{shop.url}/{article['id']}", headers=shop.boss).json()
    return [(n["supplierContactId"], n["number"]) for n in read["supplierNumbers"]]


def test_a_merge_into_a_supplier_parts_knows_nothing_about_takes_the_numbers_along(client, db_session, shop):
    duplicate, survivor = _supplier(db_session, shop, "Doppelt AG"), _supplier(db_session, shop, "Bleibt AG")
    article = a.create(client, shop, supplierNumbers=[{"supplierContactId": duplicate, "number": "D-1"}])
    message = _merged(db_session, shop.dealership_id, duplicate=uuid.UUID(duplicate), survivor=uuid.UUID(survivor))

    consumers.handle_contact_merged_message(db_session, message)
    db_session.commit()

    read = client.get(f"{shop.url}/{article['id']}", headers=shop.boss).json()
    assert read["supplierNumbers"] == [{"supplierContactId": survivor, "supplierName": "Bleibt AG", "number": "D-1"}]
    assert a.found(client, shop, "d1") == ["BB-V-1182"]


def test_a_merge_of_two_suppliers_parts_knows_moves_a_number_and_keeps_the_survivors_where_both_have_one(
    client, db_session, shop
):
    """One number per article and supplier: where both had one the survivor's stays, the other is
    dropped — out of the search, with the article's version raised and the loss audited."""

    duplicate, survivor = _supplier(db_session, shop, "Doppelt AG"), _supplier(db_session, shop, "Bleibt AG")
    only = a.create(client, shop, "A-1", "Nur beim Doppelten", supplierNumbers=[{"supplierContactId": duplicate, "number": "D-1"}])
    both = a.create(
        client,
        shop,
        "A-2",
        "Bei beiden",
        supplierNumbers=[{"supplierContactId": duplicate, "number": "D-2"}, {"supplierContactId": survivor, "number": "S-2"}],
    )
    message = _merged(db_session, shop.dealership_id, duplicate=uuid.UUID(duplicate), survivor=uuid.UUID(survivor))

    consumers.handle_contact_merged_message(db_session, message)
    db_session.commit()

    assert _numbers(client, shop, only) == [(survivor, "D-1")]
    assert _numbers(client, shop, both) == [(survivor, "S-2")]
    assert (a.found(client, shop, "d1"), a.found(client, shop, "d2"), a.found(client, shop, "s2")) == (["A-1"], [], ["A-2"])
    versions = {row.number: row.version for row in db_session.scalars(select(Article))}
    assert versions == {"A-1": 1, "A-2": 2}
    assert _audits(db_session, both["id"]) == ["create", "contact_merged"]
    assert _audits(db_session, only["id"]) == ["create"]
    assert len(db_session.scalars(select(Supplier)).all()) == 1

    # Delivered again: nothing left to move.
    consumers.handle_contact_merged_message(db_session, message)
    db_session.commit()
    assert _numbers(client, shop, both) == [(survivor, "S-2")]
