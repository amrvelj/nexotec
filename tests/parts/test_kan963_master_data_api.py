"""KAN-963: Parts' master data in Dealer Administration (slice 2, section 5) — units, article
groups, reasons; who may do what, the module (Aftersales, never the switch «Parts» alone:
ADR-258), the Betrieb's own data only, If-Match, idempotency."""

import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.parts.models.master_data import ArticleGroup, Unit
from tests import parts_support as p
from tests import setup_checklist_support as s
from tests.identity_support import PasswordLogin, cookie_headers
from tests.platform_tenant_support import ensure_platform_tenant


@pytest.fixture()
def shop(client, db_session):
    dealership_id = p.betrieb(client, db_session)
    return dealership_id, p.headers(client, db_session, dealership_id, manager=True)


def _post(client, path, body, headers, status=201):
    response = client.post(path, json=body, headers=headers)
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str | None:
    return (response.json()["error"].get("details") or {}).get("reason")


# --- units ------------------------------------------------------------------------------------


def test_a_unit_has_a_name_translations_and_takes_decimals(client, db_session, shop):
    dealership_id, boss = shop
    created = _post(
        client,
        f"{p.base(dealership_id)}/units",
        {"name": "  Liter ", "nameTranslations": {"fr": "Litre", "it": ""}, "takesDecimals": True, "sortOrder": 3},
        boss,
    )
    assert created["name"] == "Liter" and created["nameTranslations"] == {"fr": "Litre"}
    assert (created["takesDecimals"], created["seedCode"], created["sortOrder"], created["version"]) == (True, None, 3, 1)

    listed = client.get(f"{p.base(dealership_id)}/units", headers=boss)
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["items"]] == [created["id"]]

    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_unit", AuditEvent.action == "create")
    ).one()
    assert audit.after["takesDecimals"] is True and audit.tenant_id == dealership_id


def test_a_unit_takes_no_decimals_unless_said(client, shop):
    dealership_id, boss = shop
    assert _post(client, f"{p.base(dealership_id)}/units", {"name": "Stück"}, boss)["takesDecimals"] is False


def test_a_units_name_is_unique_in_the_betrieb_case_ignored(client, db_session, shop):
    dealership_id, boss = shop
    _post(client, f"{p.base(dealership_id)}/units", {"name": "Liter"}, boss)
    again = client.post(f"{p.base(dealership_id)}/units", json={"name": "LITER"}, headers=boss)
    assert again.status_code == 409 and _reason(again) == "parts_list_entry_name_taken"
    # Another Betrieb's list is its own.
    other = p.betrieb(client, db_session)
    _post(client, f"{p.base(other)}/units", {"name": "Liter"}, p.headers(client, db_session, other, manager=True))


def test_a_unit_is_changed_with_if_match_and_removed(client, db_session, shop):
    dealership_id, boss = shop
    unit = _post(client, f"{p.base(dealership_id)}/units", {"name": "Stk"}, boss)
    path = f"{p.base(dealership_id)}/units/{unit['id']}"

    assert client.patch(path, json={"name": "Stück"}, headers=boss).status_code == 400
    stale = client.patch(path, json={"name": "Stück"}, headers={**boss, "If-Match": "7"})
    assert stale.status_code == 409, stale.text
    changed = client.patch(path, json={"name": "Stück", "takesDecimals": True}, headers={**boss, "If-Match": "1"})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["name"], changed.json()["takesDecimals"], changed.json()["version"]) == ("Stück", True, 2)
    # A PATCH that changes nothing writes nothing.
    same = client.patch(path, json={"name": "Stück"}, headers={**boss, "If-Match": "2"})
    assert same.status_code == 200 and same.json()["version"] == 2

    removed = client.delete(path, headers={**boss, "If-Match": "2"})
    assert removed.status_code == 204, removed.text
    assert db_session.scalar(select(Unit.id).where(Unit.tenant_id == dealership_id)) is None
    assert client.delete(path, headers={**boss, "If-Match": "2"}).status_code == 404


def test_an_unknown_field_is_refused_never_dropped(client, shop):
    dealership_id, boss = shop
    refused = client.post(f"{p.base(dealership_id)}/units", json={"name": "Stück", "factor": "2"}, headers=boss)
    assert refused.status_code == 422, refused.text
    assert client.post(f"{p.base(dealership_id)}/units", json={"name": "   "}, headers=boss).status_code == 422


# --- article groups ---------------------------------------------------------------------------


def test_an_article_group_has_a_markup_and_the_two_ticks(client, db_session, shop):
    dealership_id, boss = shop
    plain = _post(client, f"{p.base(dealership_id)}/article-groups", {"name": "Bremsen"}, boss)
    # Nexotec ships no figure: no markup unless the Betrieb types one; no tick unless ticked.
    assert (plain["markupPercent"], plain["mayAddWithoutAsking"], plain["pairwise"]) == (None, False, False)

    group = _post(
        client,
        f"{p.base(dealership_id)}/article-groups",
        {"name": "Kleinmaterial", "markupPercent": "35.50", "mayAddWithoutAsking": True, "pairwise": True},
        boss,
    )
    assert (group["markupPercent"], group["mayAddWithoutAsking"], group["pairwise"]) == ("35.50", True, True)

    path = f"{p.base(dealership_id)}/article-groups/{group['id']}"
    cleared = client.patch(path, json={"markupPercent": None, "pairwise": False}, headers={**boss, "If-Match": "1"})
    assert cleared.status_code == 200, cleared.text
    assert (cleared.json()["markupPercent"], cleared.json()["mayAddWithoutAsking"], cleared.json()["pairwise"]) == (
        None, True, False,
    )
    row = db_session.get(ArticleGroup, uuid.UUID(group["id"]))
    db_session.refresh(row)
    assert row.markup_percent is None and row.version == 2


@pytest.mark.parametrize("markup", ["-1", "10000", "12.345", 35.5, "12,5"])
def test_a_markup_is_a_decimal_string_from_0_to_9999_99(client, shop, markup):
    dealership_id, boss = shop
    refused = client.post(
        f"{p.base(dealership_id)}/article-groups", json={"name": "Bremsen", "markupPercent": markup}, headers=boss
    )
    assert refused.status_code == 422, refused.text


# --- reasons ----------------------------------------------------------------------------------


def test_reasons_are_one_list_per_kind(client, shop):
    dealership_id, boss = shop
    path = f"{p.base(dealership_id)}/reasons"
    wrong = _post(client, path, {"kind": "return", "name": "Falsch bestellt"}, boss)
    _post(client, path, {"kind": "write_off", "name": "Beschädigt"}, boss)
    # The same name in another kind's list is another entry; in its own list it is taken.
    _post(client, path, {"kind": "stock_correction", "name": "Beschädigt"}, boss)
    again = client.post(path, json={"kind": "write_off", "name": "beschädigt"}, headers=boss)
    assert again.status_code == 409 and _reason(again) == "parts_list_entry_name_taken"

    returns = client.get(path, params={"kind": "return"}, headers=boss).json()["items"]
    assert [(item["id"], item["kind"]) for item in returns] == [(wrong["id"], "return")]
    assert len(client.get(path, headers=boss).json()["items"]) == 3
    assert client.post(path, json={"kind": "theft", "name": "Gestohlen"}, headers=boss).status_code == 422
    assert client.post(path, json={"name": "Ohne Art"}, headers=boss).status_code == 422
    # A reason keeps its kind.
    moved = client.patch(f"{path}/{wrong['id']}", json={"kind": "write_off"}, headers={**boss, "If-Match": "1"})
    assert moved.status_code == 422, moved.text


# --- who, and with which module -----------------------------------------------------------------

_LISTS = ("units", "article-groups", "reasons")


@pytest.mark.parametrize("roles", [{AccessRole.AFTERSALES}, {AccessRole.PARTS}, {AccessRole.AUDITOR}])
def test_the_desk_the_parts_store_and_the_auditor_read_and_only_the_manager_writes(client, db_session, shop, roles):
    dealership_id, _boss = shop
    reader = p.headers(client, db_session, dealership_id, roles=frozenset(roles))
    for name in _LISTS:
        assert client.get(f"{p.base(dealership_id)}/{name}", headers=reader).status_code == 200
    refused = client.post(f"{p.base(dealership_id)}/units", json={"name": "Stück"}, headers=reader)
    assert refused.status_code == 403, refused.text


@pytest.mark.parametrize("roles", [{AccessRole.TECHNICIAN}, {AccessRole.SALES}, {AccessRole.FINANCE}])
def test_the_technician_and_the_other_roles_do_not_read_the_lists(client, db_session, shop, roles):
    dealership_id, _boss = shop
    other = p.headers(client, db_session, dealership_id, roles=frozenset(roles))
    for name in _LISTS:
        assert client.get(f"{p.base(dealership_id)}/{name}", headers=other).status_code == 403


def test_without_aftersales_every_route_is_404_also_with_the_switch_parts(client, db_session):
    """ADR-258: the switch «Parts» alone opens nothing — the area needs Aftersales."""

    dealership_id = p.betrieb(client, db_session, modules=(ModuleCode.SALES, ModuleCode.PARTS))
    boss = p.headers(client, db_session, dealership_id, manager=True)
    for name in _LISTS:
        assert client.get(f"{p.base(dealership_id)}/{name}", headers=boss).status_code == 404
    assert client.post(f"{p.base(dealership_id)}/units", json={"name": "Stück"}, headers=boss).status_code == 404


def test_with_aftersales_and_without_the_switch_parts_the_lists_work(client, db_session):
    dealership_id = p.betrieb(client, db_session, modules=p.AFTERSALES)
    boss = p.headers(client, db_session, dealership_id, manager=True)
    _post(client, f"{p.base(dealership_id)}/units", {"name": "Stück"}, boss)


def test_another_betriebs_lists_are_404(client, db_session, shop):
    dealership_id, boss = shop
    other = p.betrieb(client, db_session)
    unit = _post(client, f"{p.base(other)}/units", {"name": "Stück"}, p.headers(client, db_session, other, manager=True))
    assert client.get(f"{p.base(other)}/units", headers=boss).status_code == 404
    foreign = client.patch(
        f"{p.base(dealership_id)}/units/{unit['id']}", json={"name": "Stk"}, headers={**boss, "If-Match": "1"}
    )
    assert foreign.status_code == 404, foreign.text


def test_a_post_replayed_with_its_idempotency_key_creates_one_entry(client, db_session, shop):
    dealership_id, boss = shop
    keyed = {**boss, "Idempotency-Key": str(uuid.uuid4())}
    first = _post(client, f"{p.base(dealership_id)}/units", {"name": "Stück"}, keyed)
    second = _post(client, f"{p.base(dealership_id)}/units", {"name": "Stück"}, keyed)
    assert first["id"] == second["id"]
    assert len(db_session.scalars(select(Unit).where(Unit.tenant_id == dealership_id)).all()) == 1


def test_the_platform_tenant_has_no_parts_lists(client, db_session):
    platform_id = uuid.UUID(ensure_platform_tenant(client))
    staff = p.headers(client, db_session, platform_id, manager=True, user={"id": str(uuid.uuid4())})
    for path in ("units", "article-groups", "reasons"):
        assert client.get(f"{p.base(platform_id)}/{path}", headers=staff).status_code == 404, path


def test_a_betrieb_being_set_up_reaches_the_parts_lists(client, db_session, mailbox):
    """The lists are Dealer Administration (the session guard's prefixes): a pending Betrieb's
    manager sets them up before activation; other modules stay 404."""

    dealership_id = s.pending_dealership(client, db_session, modules=(ModuleCode.AFTERSALES,))
    boss = s.manager(client, db_session, dealership_id, active=False)
    headers = cookie_headers(PasswordLogin(client, mailbox).session_cookie(boss))
    assert client.get("/v1/contacts", headers=headers).status_code == 404
    assert client.get(f"{p.base(dealership_id)}/units", headers=headers).status_code == 200
    created = client.post(f"{p.base(dealership_id)}/article-groups", json={"name": "Bremsen"}, headers=headers)
    assert created.status_code == 201, created.text
