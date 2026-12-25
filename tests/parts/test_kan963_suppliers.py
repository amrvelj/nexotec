"""KAN-963: what Parts keeps about a supplier (slice 2, section 3.2; ADR-262 (2), ADR-267;
rulings 199 and 204) — the suppliers list, the supplier, the save with its rules, who may read
and write, the label that follows the contact, and a contact merge."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.contact.models.contact import Contact, ContactRole, ContactRoleAssignment
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.base import utcnow
from app.core.permissions import ModuleCode
from app.parts import consumers
from app.parts.models.supplier import Supplier
from app.parts.services import suppliers
from tests import parts_support as p
from tests.identity_support import create_dealership
from tests.stock_support import supplier_contact
from tests.text_sort_support import text_sort_order
from tests.token_support import dealer_group_of


@pytest.fixture()
def shop(client, db_session):
    dealership_id = p.betrieb(client, db_session)
    return dealership_id, p.headers(client, db_session, dealership_id, manager=True)


def _business(db_session, dealership_id, name="Teile Muster AG", **kwargs) -> uuid.UUID:
    return supplier_contact(db_session, tenant_id=dealership_id, name=name, business=True, **kwargs)


def _url(dealership_id, contact_id=None) -> str:
    tail = f"/{contact_id}" if contact_id is not None else ""
    return f"{p.base(dealership_id)}/suppliers{tail}"


def _save(client, dealership_id, contact_id, body, headers, *, version=0, status=200):
    response = client.patch(_url(dealership_id, contact_id), json=body, headers={**headers, "If-Match": str(version)})
    assert response.status_code == status, response.text
    return response.json()


def _reason(body) -> str | None:
    return (body["error"].get("details") or {}).get("reason")


def _audits(db_session, row_id) -> list[str]:
    return list(
        db_session.scalars(
            select(AuditEvent.action).where(AuditEvent.entity_type == "parts_supplier", AuditEvent.entity_id == row_id)
        )
    )


def _take_role_away(db_session, contact_id) -> None:
    db_session.execute(
        update(ContactRoleAssignment)
        .where(ContactRoleAssignment.contact_id == contact_id, ContactRoleAssignment.role == ContactRole.SUPPLIER)
        .values(valid_to=utcnow())
    )
    db_session.commit()


_FULL = {
    "accountNumber": "104482",
    "shopUrl": "https://shop.teile-muster.example",
    "orderEmail": "bestellung@teile-muster.example",
    "deliveryTimes": "Tour 14:00 und Tour 07:30",
    "orderCutoff": "Bis 11:00 für die Tour 14:00, bis 17:00 für die Tour 07:30",
    "returnDays": 14,
    "oldPartsReturnDays": 30,
}


# --- who is a supplier ------------------------------------------------------------------------


def test_the_list_shows_business_contacts_holding_the_role_by_name(client, db_session, shop):
    """Ruling 199: a private person with the role and a business without it are not listed."""

    dealership_id, boss = shop
    zeta = _business(db_session, dealership_id, "Zeta Teile GmbH")
    alpha = _business(db_session, dealership_id, "alpha Autoteile AG")
    supplier_contact(db_session, tenant_id=dealership_id, name="Hans Privat")  # a private seller
    _business(db_session, dealership_id, "Nur Kunde AG", roles=("customer",))
    db_session.commit()

    page = client.get(_url(dealership_id), headers=boss).json()
    items = page["items"]

    # The word sort of every list (case does not lead); asked of the database, never mirrored.
    names = {"alpha Autoteile AG": str(alpha), "Zeta Teile GmbH": str(zeta)}
    assert [(item["contactId"], item["name"]) for item in items] == [
        (names[name], name) for name in text_sort_order(db_session, list(names))
    ]
    assert all(item["isSupplier"] and item["version"] == 0 and item["accountNumber"] is None for item in items)
    assert (page["nextCursor"], page["total"], page["totalIsEstimate"]) == (None, 2, False)


def test_the_list_comes_in_pages_and_each_page_carries_the_betriebs_values(client, db_session, shop):
    """Ruling 199 makes the list every company the group ever bought from, so it is paged like
    every list: the cursor is handed back as given, and Parts' values follow the page."""

    dealership_id, boss = shop
    ids = {name: _business(db_session, dealership_id, name) for name in ("Anker AG", "Berna AG", "Cito AG")}
    db_session.commit()
    _save(client, dealership_id, ids["Cito AG"], {"accountNumber": "C-3"}, boss)

    first = client.get(_url(dealership_id), params={"limit": 2}, headers=boss).json()
    second = client.get(_url(dealership_id), params={"limit": 2, "cursor": first["nextCursor"]}, headers=boss).json()

    assert [item["name"] for item in first["items"]] == ["Anker AG", "Berna AG"]
    assert (first["total"], first["totalIsEstimate"]) == (3, False)
    assert first["nextCursor"]
    assert [(item["name"], item["accountNumber"], item["version"]) for item in second["items"]] == [("Cito AG", "C-3", 1)]
    assert second["nextCursor"] is None


def test_a_merged_supplier_leaves_the_list(client, db_session, shop):
    dealership_id, boss = shop
    duplicate = _business(db_session, dealership_id, "Doppelt AG")
    survivor = _business(db_session, dealership_id, "Bleibt AG")
    db_session.commit()
    _merged(db_session, dealership_id, duplicate=duplicate, survivor=survivor)

    page = client.get(_url(dealership_id), headers=boss).json()

    assert [(item["contactId"], item["name"]) for item in page["items"]] == [(str(survivor), "Bleibt AG")]
    assert page["total"] == 1


def test_a_cursor_nobody_issued_and_a_limit_out_of_range_are_refused(client, db_session, shop):
    dealership_id, boss = shop

    refused = client.get(_url(dealership_id), params={"cursor": "bm9wZQ=="}, headers=boss)

    assert (refused.status_code, _reason(refused.json())) == (400, "cursor_invalid")
    for limit in (0, 101):
        assert client.get(_url(dealership_id), params={"limit": limit}, headers=boss).status_code == 422


def test_a_supplier_nothing_was_saved_about_reads_empty_and_keeps_no_row(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    body = client.get(_url(dealership_id, contact_id), headers=boss).json()

    assert body == {
        "contactId": str(contact_id),
        "name": "Teile Muster AG",
        "isSupplier": True,
        "accountNumber": None,
        "shopUrl": None,
        "orderEmail": None,
        "deliveryTimes": None,
        "orderCutoff": None,
        "returnDays": None,
        "oldPartsReturnDays": None,
        "version": 0,
    }
    assert db_session.scalar(select(Supplier.id).where(Supplier.contact_id == contact_id)) is None


@pytest.mark.parametrize(
    "business, roles, reason",
    [
        (False, ("supplier",), "parts_supplier_business_required"),  # ruling 199: a private seller
        (True, ("customer",), "parts_supplier_role_required"),
        (False, ("customer",), "parts_supplier_role_required"),
    ],
)
def test_a_contact_that_is_no_parts_supplier_is_404_to_read_and_409_to_save(
    client, db_session, shop, business, roles, reason
):
    dealership_id, boss = shop
    contact_id = supplier_contact(db_session, tenant_id=dealership_id, name="Kein Lieferant", business=business, roles=roles)
    db_session.commit()

    assert client.get(_url(dealership_id, contact_id), headers=boss).status_code == 404
    refused = _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss, status=409)

    assert _reason(refused) == reason
    assert db_session.scalar(select(Supplier.id).where(Supplier.contact_id == contact_id)) is None


def test_a_contact_nobody_has_and_another_groups_contact_are_404(client, db_session, shop):
    dealership_id, boss = shop
    elsewhere = p.betrieb(client, db_session)
    foreign = _business(db_session, elsewhere, "Fremde Teile AG")
    db_session.commit()

    for contact_id in (uuid.uuid4(), foreign):
        assert client.get(_url(dealership_id, contact_id), headers=boss).status_code == 404
        _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss, status=404)
    assert client.get(_url(dealership_id), headers=boss).json()["items"] == []
    # Another Betrieb's address with this Betrieb's token: 404 on every route (rule 7).
    assert client.get(_url(elsewhere), headers=boss).status_code == 404
    assert client.get(_url(elsewhere, foreign), headers=boss).status_code == 404
    _save(client, elsewhere, foreign, {"accountNumber": "1"}, boss, status=404)
    assert db_session.scalar(select(Supplier.id)) is None


def test_a_contact_that_lost_the_role_keeps_what_parts_knew_and_takes_no_save(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    _save(client, dealership_id, contact_id, {"accountNumber": "104482"}, boss)
    _take_role_away(db_session, contact_id)

    body = client.get(_url(dealership_id, contact_id), headers=boss).json()
    refused = _save(client, dealership_id, contact_id, {"accountNumber": "9"}, boss, version=1, status=409)

    assert (body["isSupplier"], body["accountNumber"], body["version"]) == (False, "104482", 1)
    assert _reason(refused) == "parts_supplier_role_required"
    assert client.get(_url(dealership_id), headers=boss).json()["items"] == []


# --- the save ---------------------------------------------------------------------------------


def test_the_first_save_creates_the_row_and_every_field_is_kept(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    saved = _save(client, dealership_id, contact_id, _FULL, boss)

    assert saved == {"contactId": str(contact_id), "name": "Teile Muster AG", "isSupplier": True, "version": 1, **_FULL}
    row = db_session.scalars(select(Supplier).where(Supplier.contact_id == contact_id)).one()
    assert (row.tenant_id, row.contact_label, row.return_days) == (dealership_id, "Teile Muster AG", 14)
    assert _audits(db_session, row.id) == ["create"]
    assert client.get(_url(dealership_id), headers=boss).json()["items"][0]["orderCutoff"] == _FULL["orderCutoff"]


def test_a_save_changes_the_fields_named_and_a_blank_clears_one(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    _save(client, dealership_id, contact_id, _FULL, boss)

    saved = _save(
        client, dealership_id, contact_id, {"accountNumber": "  K-20317 ", "orderCutoff": "  ", "returnDays": None}, boss,
        version=1,
    )

    assert saved == {
        "contactId": str(contact_id),
        "name": "Teile Muster AG",
        "isSupplier": True,
        **_FULL,
        "accountNumber": "K-20317",
        "orderCutoff": None,
        "returnDays": None,
        "version": 2,
    }


def test_a_save_that_changes_nothing_writes_nothing(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    _save(client, dealership_id, contact_id, _FULL, boss)

    again = _save(client, dealership_id, contact_id, {"accountNumber": "104482", "returnDays": 14}, boss, version=1)
    empty_first = _save(
        client, dealership_id, _business(db_session, dealership_id, "Leer AG"), {"accountNumber": " ", "orderCutoff": None},
        boss,
    )

    row = db_session.scalars(select(Supplier).where(Supplier.contact_id == contact_id)).one()
    assert (again["version"], _audits(db_session, row.id)) == (1, ["create"])
    assert empty_first["version"] == 0
    assert len(db_session.scalars(select(Supplier).where(Supplier.tenant_id == dealership_id)).all()) == 1


def test_a_save_takes_if_match_zero_while_there_is_no_row_and_the_version_after(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    missing = client.patch(_url(dealership_id, contact_id), json={"accountNumber": "1"}, headers=boss)
    early = _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss, version=1, status=409)
    _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss)
    second_first = _save(client, dealership_id, contact_id, {"accountNumber": "2"}, boss, status=409)
    stale = _save(client, dealership_id, contact_id, {"accountNumber": "3"}, boss, version=5, status=409)

    assert missing.status_code == 400
    assert early["error"]["details"]["currentVersion"] == 0
    assert second_first["error"]["details"]["currentVersion"] == 1
    assert stale["error"]["details"]["currentVersion"] == 1
    assert client.get(_url(dealership_id, contact_id), headers=boss).json()["accountNumber"] == "1"


@pytest.mark.parametrize(
    "address",
    [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "ftp://shop.example",
        "shop.teile-muster.example",
        "//shop.example",
        "https://",
        "https://shop.example/a b",
        "https://shop.example/\u0000",
        "https://" + "a" * 500 + ".example",
        # A login typed into the address would sit in the row, the audit log and the export.
        "https://garage:Geheim123@shop.example/login",
        "https://garage@shop.example",
        "https://:Geheim123@shop.example",
    ],
)
def test_the_shops_address_is_an_http_address_or_refused(client, db_session, shop, address):
    """ADR-267 (5): the screen opens it in a new tab, so the API keeps nothing else."""

    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    _save(client, dealership_id, contact_id, {"shopUrl": address}, boss, status=422)

    assert db_session.scalar(select(Supplier.id).where(Supplier.contact_id == contact_id)) is None


@pytest.mark.parametrize("address", ["http://shop.example", "HTTPS://Shop.Example/katalog?kunde=104482#teile"])
def test_an_http_address_is_kept_as_typed(client, db_session, shop, address):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    assert _save(client, dealership_id, contact_id, {"shopUrl": f"  {address} "}, boss)["shopUrl"] == address


@pytest.mark.parametrize(
    "body",
    [
        {"orderEmail": "bestellung"},
        {"orderEmail": "a@b"},
        {"returnDays": 0},
        {"returnDays": 3651},
        {"oldPartsReturnDays": -1},
        {"returnDays": 1.5},
        {"accountNumber": "x" * 61},
        {"orderCutoff": "x" * 301},
        {"deliveryTimes": "x" * 301},
        {"name": "Anders AG"},
        {"contactId": str(uuid.uuid4())},
    ],
)
def test_a_field_that_cannot_be_meant_and_an_unknown_field_are_refused(client, db_session, shop, body):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    _save(client, dealership_id, contact_id, body, boss, status=422)


def test_the_periods_take_one_day_and_ten_years(client, db_session, shop):
    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    saved = _save(client, dealership_id, contact_id, {"returnDays": 1, "oldPartsReturnDays": 3650}, boss)

    assert (saved["returnDays"], saved["oldPartsReturnDays"]) == (1, 3650)


# --- whose it is, and who may -------------------------------------------------------------------


def test_what_parts_keeps_is_the_betriebs_own_also_inside_one_group(client, db_session, shop):
    """Contacts are the group's (ADR-014); the customer number there is each Betrieb's own."""

    dealership_id, boss = shop
    sister = uuid.UUID(create_dealership(client, dealerGroupId=str(dealer_group_of(dealership_id))))
    for module in p.AFTERSALES:
        from app.platform.organisation.models.module_entitlement import ModuleEntitlement

        db_session.add(ModuleEntitlement(dealership_id=sister, module=module))
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    sister_boss = p.headers(client, db_session, sister, manager=True)

    _save(client, dealership_id, contact_id, {"accountNumber": "104482"}, boss)
    at_sister = client.get(_url(sister, contact_id), headers=sister_boss).json()
    _save(client, sister, contact_id, {"accountNumber": "S-7"}, sister_boss)

    assert (at_sister["name"], at_sister["accountNumber"], at_sister["version"]) == ("Teile Muster AG", None, 0)
    assert client.get(_url(dealership_id, contact_id), headers=boss).json()["accountNumber"] == "104482"
    assert client.get(_url(sister, contact_id), headers=sister_boss).json()["accountNumber"] == "S-7"
    # Another Betrieb's path is 404, the group's included (rule 7).
    assert client.get(_url(sister, contact_id), headers=boss).status_code == 404
    assert client.get(_url(sister), headers=boss).status_code == 404


@pytest.mark.parametrize("roles", [{AccessRole.AFTERSALES}, {AccessRole.AUDITOR}])
def test_the_desk_and_the_auditor_read_and_do_not_write(client, db_session, shop, roles):
    dealership_id, _boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    reader = p.headers(client, db_session, dealership_id, roles=frozenset(roles))

    assert client.get(_url(dealership_id), headers=reader).status_code == 200
    assert client.get(_url(dealership_id, contact_id), headers=reader).status_code == 200
    _save(client, dealership_id, contact_id, {"accountNumber": "1"}, reader, status=403)


def test_the_role_parts_writes_as_the_manager_does(client, db_session, shop):
    """Ruling 204: the same hands as «change articles and prices»."""

    dealership_id, _boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    store = p.headers(client, db_session, dealership_id, roles=frozenset({AccessRole.PARTS}))

    assert _save(client, dealership_id, contact_id, {"accountNumber": "1"}, store)["version"] == 1


# Finanzen is not among them: it reads Werkstatt in full, with prices (KAN-872, Anto 24.12.2026).
@pytest.mark.parametrize("roles", [{AccessRole.TECHNICIAN}, {AccessRole.SALES}, {AccessRole.INVENTORY}])
def test_the_technician_and_the_other_roles_read_nothing(client, db_session, shop, roles):
    dealership_id, _boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    other = p.headers(client, db_session, dealership_id, roles=frozenset(roles))

    assert client.get(_url(dealership_id), headers=other).status_code == 403
    assert client.get(_url(dealership_id, contact_id), headers=other).status_code == 403
    _save(client, dealership_id, contact_id, {"accountNumber": "1"}, other, status=403)


def test_without_aftersales_every_route_is_404_also_with_the_switch_parts(client, db_session):
    """ADR-258: suppliers belong to every Betrieb with Aftersales; the switch alone opens nothing."""

    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.SALES, ModuleCode.PARTS))
    boss = p.headers(client, db_session, dealership_id, manager=True)
    contact_id = _business(db_session, dealership_id)
    db_session.commit()

    assert client.get(_url(dealership_id), headers=boss).status_code == 404
    assert client.get(_url(dealership_id, contact_id), headers=boss).status_code == 404
    _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss, status=404)


# --- the label follows the contact ------------------------------------------------------------


def _row(db_session, dealership_id, contact_id) -> Supplier:
    db_session.expire_all()
    return db_session.scalars(
        select(Supplier).where(Supplier.tenant_id == dealership_id, Supplier.contact_id == contact_id)
    ).one()


def test_the_nightly_job_takes_the_contacts_new_name_without_a_version_bump(client, db_session, shop):
    dealership_id, boss = shop
    renamed = _business(db_session, dealership_id, "Alt AG")
    same = _business(db_session, dealership_id, "Bleibt AG")
    db_session.commit()
    for contact_id in (renamed, same):
        _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss)
    long_ago = utcnow() - dt.timedelta(days=3)
    db_session.execute(update(Supplier).values(contact_label_refreshed_at=long_ago))
    db_session.execute(update(Contact).where(Contact.id == renamed).values(company_name="Neu AG"))
    db_session.commit()

    assert suppliers.oldest_supplier_label_age_seconds(db_session) > 2 * 86400
    report = suppliers.refresh_supplier_labels(db_session)

    moved, kept = _row(db_session, dealership_id, renamed), _row(db_session, dealership_id, same)
    assert [(old, new) for _id, old, new in report.changed] == [("Alt AG", "Neu AG")]
    assert (report.restamped, report.unresolved) == (1, [])
    assert (moved.contact_label, moved.version, kept.contact_label, kept.version) == ("Neu AG", 1, "Bleibt AG", 1)
    assert suppliers.oldest_supplier_label_age_seconds(db_session) < 3600


def test_the_nightly_job_leaves_a_row_whose_contact_is_gone_or_merged(client, db_session, shop):
    dealership_id, boss = shop
    gone = _business(db_session, dealership_id, "Weg AG")
    merged = _business(db_session, dealership_id, "Doppelt AG")
    survivor = _business(db_session, dealership_id, "Bleibt AG")
    db_session.commit()
    for contact_id in (gone, merged):
        _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss)
    orphan, on_merged = _row(db_session, dealership_id, gone), _row(db_session, dealership_id, merged)
    long_ago = utcnow() - dt.timedelta(days=3)
    db_session.execute(update(Supplier).values(contact_label_refreshed_at=long_ago))
    db_session.execute(update(Supplier).where(Supplier.id == orphan.id).values(contact_id=uuid.uuid4()))
    db_session.commit()
    _merged(db_session, dealership_id, duplicate=merged, survivor=survivor)  # the consumer has not run

    report = suppliers.refresh_supplier_labels(db_session)

    assert sorted(row_id for row_id, _contact in report.unresolved) == sorted([orphan.id, on_merged.id])
    assert (report.changed, report.restamped) == ([], 0)
    assert _row(db_session, dealership_id, merged).contact_label == "Doppelt AG"  # never the survivor's name
    assert suppliers.oldest_supplier_label_age_seconds(db_session) > 2 * 86400  # the alarm shows it


def test_no_row_no_label_age(db_session):
    assert suppliers.oldest_supplier_label_age_seconds(db_session) is None


# --- a contact merge --------------------------------------------------------------------------


def _merged(db_session, dealership_id, *, duplicate, survivor):
    from tests.sales.test_sales_contact_merged_consumer import _merge

    message = _merge(db_session, duplicate_id=duplicate, survivor_id=survivor, group_id=dealer_group_of(dealership_id))
    db_session.commit()
    return message


def test_a_merge_moves_the_row_to_a_survivor_that_has_none(client, db_session, shop):
    dealership_id, boss = shop
    duplicate = _business(db_session, dealership_id, "Doppelt AG")
    survivor = _business(db_session, dealership_id, "Bleibt AG")
    db_session.commit()
    _save(client, dealership_id, duplicate, _FULL, boss)
    row_id = _row(db_session, dealership_id, duplicate).id
    message = _merged(db_session, dealership_id, duplicate=duplicate, survivor=survivor)

    consumers.handle_contact_merged_message(db_session, message)
    db_session.commit()

    row = _row(db_session, dealership_id, survivor)
    assert (row.id, row.contact_label, row.account_number, row.version) == (row_id, "Bleibt AG", "104482", 2)
    assert _audits(db_session, row_id) == ["create", "contact_merged"]
    assert client.get(_url(dealership_id, survivor), headers=boss).json()["accountNumber"] == "104482"
    assert client.get(_url(dealership_id, duplicate), headers=boss).status_code == 404


def test_a_merge_into_a_survivor_with_a_row_keeps_its_values_and_fills_its_blanks(client, db_session, shop):
    dealership_id, boss = shop
    duplicate = _business(db_session, dealership_id, "Doppelt AG")
    survivor = _business(db_session, dealership_id, "Bleibt AG")
    db_session.commit()
    _save(client, dealership_id, duplicate, _FULL, boss)
    _save(client, dealership_id, survivor, {"accountNumber": "K-20317", "returnDays": 10}, boss)
    duplicate_row, survivor_row = _row(db_session, dealership_id, duplicate).id, _row(db_session, dealership_id, survivor).id
    message = _merged(db_session, dealership_id, duplicate=duplicate, survivor=survivor)

    consumers.handle_contact_merged_message(db_session, message)
    db_session.commit()

    body = client.get(_url(dealership_id, survivor), headers=boss).json()
    assert body == {
        "contactId": str(survivor),
        "name": "Bleibt AG",
        "isSupplier": True,
        **_FULL,
        "accountNumber": "K-20317",
        "returnDays": 10,
        "version": 2,
    }
    assert db_session.get(Supplier, duplicate_row) is None
    assert _audits(db_session, duplicate_row) == ["create", "delete"]
    assert _audits(db_session, survivor_row) == ["create", "contact_merged"]
    gone = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == duplicate_row, AuditEvent.action == "delete")
    ).one()
    assert (gone.reason, gone.after) == (
        "contact_merged",
        {"mergedIntoSupplierId": str(survivor_row), "mergedIntoContactId": str(survivor)},
    )


def test_a_merge_whose_survivor_was_merged_on_moves_the_row_to_the_end_of_the_chain(client, db_session, shop):
    dealership_id, boss = shop
    first, second, last = (_business(db_session, dealership_id, name) for name in ("Eins AG", "Zwei AG", "Drei AG"))
    db_session.commit()
    _save(client, dealership_id, first, {"accountNumber": "1"}, boss)
    message = _merged(db_session, dealership_id, duplicate=first, survivor=second)
    _merged(db_session, dealership_id, duplicate=second, survivor=last)  # before the first fact is consumed

    consumers.handle_contact_merged_message(db_session, message)
    db_session.commit()

    row = _row(db_session, dealership_id, last)
    assert (row.contact_label, row.account_number) == ("Drei AG", "1")
    assert db_session.scalar(select(Supplier.id).where(Supplier.contact_id.in_([first, second]))) is None


def test_a_survivor_the_group_cannot_read_takes_the_row_and_keeps_the_old_name(client, db_session, shop):
    """The id moves (the merge is a fact); the name is not invented — the nightly job relabels
    the row once the contact can be read, and reports it until then."""

    dealership_id, boss = shop
    duplicate = _business(db_session, dealership_id, "Doppelt AG")
    db_session.commit()
    _save(client, dealership_id, duplicate, {"accountNumber": "1"}, boss)
    nobody = uuid.uuid4()

    moved = suppliers.repoint_merged_supplier(
        db_session, group_id=dealer_group_of(dealership_id), duplicate_id=duplicate, target_id=nobody
    )
    db_session.commit()

    row = _row(db_session, dealership_id, nobody)
    assert (moved, row.contact_label, row.version) == (1, "Doppelt AG", 2)


def test_a_writer_past_the_lock_meets_the_unique_constraint_as_a_stale_save(client, db_session, shop, monkeypatch):
    """The database's own answer to two rows for one Betrieb and contact, for whoever did not
    take the contact's lock: the first save's row is not seen, the insert is refused, and the
    caller reads it as what every stale save is — 409 with the version the row has now, which
    is what the SPA reads (`currentVersion`)."""

    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    _save(client, dealership_id, contact_id, {"accountNumber": "A"}, boss)
    real, reads = suppliers._row, []

    def blind_once(*args, **kwargs):
        # The save's own read, before the insert, sees nothing; the read after the refusal is real.
        reads.append(1)
        return None if len(reads) == 1 else real(*args, **kwargs)

    monkeypatch.setattr(suppliers, "_row", blind_once)

    refused = _save(client, dealership_id, contact_id, {"accountNumber": "B"}, boss, status=409)

    monkeypatch.undo()
    assert len(reads) == 2
    assert refused["error"]["details"] == {"ifMatchVersion": 0, "currentVersion": 1}
    assert _row(db_session, dealership_id, contact_id).account_number == "A"


def test_a_merge_moves_the_row_of_every_betrieb_of_the_group_and_a_redelivery_moves_nothing(client, db_session, shop):
    from app.platform.organisation.models.module_entitlement import ModuleEntitlement

    dealership_id, boss = shop
    sister = uuid.UUID(create_dealership(client, dealerGroupId=str(dealer_group_of(dealership_id))))
    db_session.add(ModuleEntitlement(dealership_id=sister, module=ModuleCode.AFTERSALES))
    duplicate = _business(db_session, dealership_id, "Doppelt AG")
    survivor = _business(db_session, dealership_id, "Bleibt AG")
    db_session.commit()
    sister_boss = p.headers(client, db_session, sister, manager=True)
    _save(client, dealership_id, duplicate, {"accountNumber": "A"}, boss)
    _save(client, sister, duplicate, {"accountNumber": "B"}, sister_boss)
    message = _merged(db_session, dealership_id, duplicate=duplicate, survivor=survivor)

    for _delivery in range(2):
        consumers.handle_contact_merged_message(db_session, message)
        db_session.commit()

    assert (_row(db_session, dealership_id, survivor).account_number, _row(db_session, sister, survivor).account_number) == ("A", "B")
    assert db_session.scalar(select(Supplier.id).where(Supplier.contact_id == duplicate)) is None
    assert _row(db_session, dealership_id, survivor).version == 2


@pytest.fixture()
def _clean_registry():
    from app.core.daily_scheduler import _REGISTRY

    _REGISTRY.clear()
    yield
    _REGISTRY.clear()


def test_the_worker_registers_the_merge_consumer_and_the_daily_job(_clean_registry):
    from app import worker
    from app.core.daily_scheduler import registered_job_names
    from tests.cross_context.test_consumer_redelivery_idempotency import _RecordingTransport

    transport = _RecordingTransport()
    worker.register_handlers(transport)
    worker.register_daily_jobs()

    event_type, handler = transport.registrations["parts.contact_merged"]
    assert (event_type, handler) == ("contact.merged", consumers.handle_contact_merged_message)
    names = registered_job_names()
    assert names.index("parts.supplier_labels") < names.index("reconciliation.run_all")


def test_the_heartbeat_records_the_age_of_the_stalest_supplier_label(client, db_session, shop, monkeypatch):
    from app import worker

    dealership_id, boss = shop
    contact_id = _business(db_session, dealership_id)
    db_session.commit()
    _save(client, dealership_id, contact_id, {"accountNumber": "1"}, boss)
    db_session.execute(update(Supplier).values(contact_label_refreshed_at=utcnow() - dt.timedelta(days=3)))
    db_session.commit()
    recorded: dict[str, float | None] = {}
    monkeypatch.setattr(worker, "record_label_age_seconds", lambda label, age: recorded.__setitem__(label, age))

    worker._heartbeat(db_session, worker.InProcessTransport(lambda: db_session))

    assert recorded["parts.supplier"] > 2 * 86400
