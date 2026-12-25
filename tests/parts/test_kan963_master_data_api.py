"""KAN-963: Parts' master data in Dealer Administration (slice 2, section 5) — units, article
groups, reasons; who may do what, the module (Aftersales, never the switch «Parts» alone:
ADR-258), the Betrieb's own data only, If-Match, idempotency."""

import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.core.text_fold import fold_name
from app.parts.api import master_data as master_data_api
from app.parts.models.master_data import ArticleGroup, Unit
from app.parts.services import master_data as lists
from app.parts.services import starting_article_groups as groups_set
from app.parts.services import starting_units as units
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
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


@pytest.mark.parametrize(
    ("first", "again"),
    [
        ("Stück", "STÜCK"),  # beyond ASCII: the database's ctype does not decide
        ("Stück", "Stu\u0308ck"),  # the same letters, composed another way
        ("Strasse", "STRAẞE"),  # the fold, not only the lower case
        ("Liter  gross", " liter GROSS "),
    ],
)
def test_a_name_is_compared_on_its_folded_key(client, shop, first, again):
    dealership_id, boss = shop
    _post(client, f"{p.base(dealership_id)}/units", {"name": first}, boss)
    refused = client.post(f"{p.base(dealership_id)}/units", json={"name": again}, headers=boss)
    assert refused.status_code == 409 and _reason(refused) == "parts_list_entry_name_taken", refused.text
    assert fold_name(first) == fold_name(again)


def test_the_key_follows_the_name(client, db_session, shop):
    dealership_id, boss = shop
    unit = _post(client, f"{p.base(dealership_id)}/units", {"name": "Stück"}, boss)
    row = db_session.get(Unit, uuid.UUID(unit["id"]))
    assert row.name_key == "stück"
    renamed = client.patch(
        f"{p.base(dealership_id)}/units/{unit['id']}", json={"name": "Dose"}, headers={**boss, "If-Match": "1"}
    )
    assert renamed.status_code == 200, renamed.text
    db_session.refresh(row)
    assert row.name_key == "dose"
    # The name it left is free again; the one it took is taken.
    _post(client, f"{p.base(dealership_id)}/units", {"name": "STÜCK"}, boss)
    assert client.post(f"{p.base(dealership_id)}/units", json={"name": "DOSE"}, headers=boss).status_code == 409


def test_the_unique_index_refuses_a_writer_that_got_past_the_check(client, db_session, shop, monkeypatch):
    """The service's own check runs under the Betrieb's lock; the unique index is for a writer
    that bypasses it. With the check blind, a create and a rename still end in the same 409."""

    dealership_id, boss = shop
    _post(client, f"{p.base(dealership_id)}/units", {"name": "Liter"}, boss)
    other = _post(client, f"{p.base(dealership_id)}/units", {"name": "Meter"}, boss)
    monkeypatch.setattr(lists, "name_taken", lambda *args, **kwargs: False)

    created = client.post(f"{p.base(dealership_id)}/units", json={"name": "LITER"}, headers=boss)
    assert created.status_code == 409 and _reason(created) == "parts_list_entry_name_taken", created.text
    renamed = client.patch(
        f"{p.base(dealership_id)}/units/{other['id']}", json={"name": "liter"}, headers={**boss, "If-Match": "1"}
    )
    assert renamed.status_code == 409 and _reason(renamed) == "parts_list_entry_name_taken", renamed.text

    db_session.expire_all()
    rows = db_session.scalars(select(Unit).where(Unit.tenant_id == dealership_id).order_by(Unit.name)).all()
    assert [(row.name, row.version) for row in rows] == [("Liter", 1), ("Meter", 1)]


# --- a unit of the starting set is a sample (ruling 174) ------------------------------------------


@pytest.fixture()
def samples(client, db_session, shop):
    """The Betrieb with Nexotec's five units copied, as the grant of Aftersales copies them."""

    dealership_id, boss = shop
    assert units.copy_starting_units(db_session, dealership_id=dealership_id, source_event_id=None) is True
    db_session.commit()
    listed = client.get(f"{p.base(dealership_id)}/units", headers=boss).json()["items"]
    return dealership_id, boss, {item["seedCode"]: item for item in listed}


def test_a_copied_unit_reads_as_a_sample_and_a_unit_the_manager_made_does_not(client, samples):
    dealership_id, boss, by_code = samples
    assert len(by_code) == 5 and all(item["isSample"] is True for item in by_code.values())
    own = _post(client, f"{p.base(dealership_id)}/units", {"name": "Dose"}, boss)
    assert (own["isSample"], own["seedCode"]) == (False, None)


def test_a_change_ends_the_sample_and_a_patch_that_changes_nothing_does_not(client, db_session, samples):
    dealership_id, boss, by_code = samples
    path = f"{p.base(dealership_id)}/units/{by_code['unit.litre']['id']}"

    same = client.patch(path, json={"name": "Liter", "takesDecimals": True}, headers={**boss, "If-Match": "1"})
    assert same.status_code == 200, same.text
    assert (same.json()["isSample"], same.json()["version"]) == (True, 1)

    changed = client.patch(path, json={"takesDecimals": False}, headers={**boss, "If-Match": "1"})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["isSample"], changed.json()["seedCode"], changed.json()["version"]) == (False, "unit.litre", 2)
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_unit", AuditEvent.action == "update")
    ).one()
    assert (audit.before["isSample"], audit.after["isSample"]) == (True, False)
    assert (audit.before["seedCode"], audit.after["seedCode"]) == ("unit.litre", "unit.litre")


def test_confirming_keeps_the_unit_as_it_is_and_ends_the_sample(client, db_session, samples):
    dealership_id, boss, by_code = samples
    piece = by_code["unit.piece"]
    path = f"{p.base(dealership_id)}/units/{piece['id']}/confirmation"

    assert client.post(path, headers=boss).status_code == 400
    assert client.post(path, headers={**boss, "If-Match": "7"}).status_code == 409
    confirmed = client.post(path, headers={**boss, "If-Match": "1"})
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert (body["isSample"], body["version"], body["name"], body["seedCode"]) == (False, 2, "Stück", "unit.piece")
    assert body["nameTranslations"] == piece["nameTranslations"] and body["takesDecimals"] is False

    # Confirming a unit that is no sample changes nothing.
    again = client.post(path, headers={**boss, "If-Match": "2"})
    assert again.status_code == 200 and again.json()["version"] == 2, again.text
    [audit] = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_unit", AuditEvent.action == "confirm")
    ).all()
    assert audit.entity_id == uuid.UUID(piece["id"]) and audit.tenant_id == dealership_id
    assert (audit.before["isSample"], audit.after["isSample"]) == (True, False)
    assert {**audit.before, "isSample": False} == audit.after


def test_only_the_manager_confirms_and_only_the_betriebs_own_unit(client, db_session, samples):
    dealership_id, boss, by_code = samples
    path = f"{p.base(dealership_id)}/units/{by_code['unit.set']['id']}/confirmation"
    desk = p.headers(client, db_session, dealership_id, roles=frozenset({AccessRole.AFTERSALES, AccessRole.PARTS}))
    assert client.post(path, headers={**desk, "If-Match": "1"}).status_code == 403

    other = p.betrieb(client, db_session)
    stranger = p.headers(client, db_session, other, manager=True)
    assert client.post(path, headers={**stranger, "If-Match": "1"}).status_code == 404
    reached = client.post(
        f"{p.base(other)}/units/{by_code['unit.set']['id']}/confirmation", headers={**stranger, "If-Match": "1"}
    )
    assert reached.status_code == 404, reached.text
    assert client.post(f"{p.base(dealership_id)}/units/{uuid.uuid4()}/confirmation", headers={**boss, "If-Match": "1"}).status_code == 404

    row = db_session.get(Unit, uuid.UUID(by_code["unit.set"]["id"]))
    db_session.refresh(row)
    assert (row.is_sample, row.version) == (True, 1)


def test_a_confirmation_replayed_with_its_idempotency_key_confirms_once(client, db_session, samples):
    dealership_id, boss, by_code = samples
    path = f"{p.base(dealership_id)}/units/{by_code['unit.gram']['id']}/confirmation"
    keyed = {**boss, "If-Match": "1", "Idempotency-Key": str(uuid.uuid4())}
    first = client.post(path, headers=keyed)
    second = client.post(path, headers=keyed)
    assert first.status_code == 200 and second.status_code == 200, second.text
    assert first.json() == second.json() and second.json()["version"] == 2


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


@pytest.fixture()
def group_samples(client, db_session, shop):
    """The Betrieb with Nexotec's seven article groups copied, as the grant of Aftersales copies them."""

    dealership_id, boss = shop
    assert groups_set.copy_starting_article_groups(db_session, dealership_id=dealership_id, source_event_id=None) is True
    db_session.commit()
    listed = client.get(f"{p.base(dealership_id)}/article-groups", headers=boss).json()["items"]
    return dealership_id, boss, {item["seedCode"]: item for item in listed}


def test_the_groups_of_the_set_read_as_samples_and_ersatzteile_as_the_default(client, group_samples):
    """Check 209 at the API: the seven groups, names only, «Ersatzteile» the default."""

    dealership_id, boss, by_code = group_samples
    assert list(by_code) == [seed.code for seed in groups_set.GROUPS_OF_THE_SET]
    assert all(item["isSample"] is True for item in by_code.values())
    assert [code for code, item in by_code.items() if item["isDefault"]] == [groups_set.DEFAULT_CODE]
    assert all(
        (item["markupPercent"], item["mayAddWithoutAsking"], item["pairwise"]) == (None, False, False)
        for item in by_code.values()
    )
    own = _post(client, f"{p.base(dealership_id)}/article-groups", {"name": "Bremsen"}, boss)
    assert (own["isSample"], own["seedCode"], own["isDefault"]) == (False, None, False)


def test_the_default_moves_with_if_match_and_only_the_manager_moves_it(client, db_session, group_samples):
    dealership_id, boss, by_code = group_samples
    tyres = by_code["article_group.tyres_and_wheels"]
    path = f"{p.base(dealership_id)}/article-groups/{tyres['id']}/default"
    desk = p.headers(client, db_session, dealership_id, roles=frozenset({AccessRole.AFTERSALES, AccessRole.PARTS}))
    assert client.post(path, headers={**desk, "If-Match": "1"}).status_code == 403
    assert client.post(path, headers=boss).status_code == 400  # If-Match is required
    stale = client.post(path, headers={**boss, "If-Match": "7"})
    assert stale.status_code == 409, stale.text

    moved = client.post(path, headers={**boss, "If-Match": "1", "Idempotency-Key": str(uuid.uuid4())})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["isDefault"], moved.json()["version"], moved.json()["isSample"]) == (True, 2, True)
    listed = client.get(f"{p.base(dealership_id)}/article-groups", headers=boss).json()["items"]
    assert [item["seedCode"] for item in listed if item["isDefault"]] == ["article_group.tyres_and_wheels"]

    other = p.betrieb(client, db_session)
    stranger = p.headers(client, db_session, other, manager=True)
    assert client.post(path, headers={**stranger, "If-Match": "2"}).status_code == 404


def test_choosing_the_default_that_only_happened_marks_it_chosen_and_choosing_it_again_changes_nothing(
    client, db_session, group_samples
):
    """The copy's «Ersatzteile» is the default by the copy, not by the manager; choosing it makes
    it the manager's choice (a new version), which a later edition of the set leaves alone."""

    dealership_id, boss, by_code = group_samples
    spare_parts = by_code[groups_set.DEFAULT_CODE]
    path = f"{p.base(dealership_id)}/article-groups/{spare_parts['id']}/default"
    row = db_session.get(ArticleGroup, uuid.UUID(spare_parts["id"]))
    assert (row.is_default, row.default_chosen) == (True, False)

    chosen = client.post(path, headers={**boss, "If-Match": "1"})
    assert chosen.status_code == 200, chosen.text
    assert (chosen.json()["isDefault"], chosen.json()["version"]) == (True, 2)
    db_session.refresh(row)
    assert row.default_chosen is True

    again = client.post(path, headers={**boss, "If-Match": "2"})
    assert again.status_code == 200 and again.json()["version"] == 2


def test_the_default_group_is_not_deleted_while_another_group_exists(client, group_samples):
    dealership_id, boss, by_code = group_samples
    spare_parts = by_code[groups_set.DEFAULT_CODE]
    refused = client.delete(f"{p.base(dealership_id)}/article-groups/{spare_parts['id']}", headers={**boss, "If-Match": "1"})
    assert (refused.status_code, _reason(refused)) == (409, "parts_article_group_is_default")


def test_a_group_sample_is_confirmed_with_if_match(client, db_session, group_samples):
    dealership_id, boss, by_code = group_samples
    sundries = by_code["article_group.sundries"]
    path = f"{p.base(dealership_id)}/article-groups/{sundries['id']}/confirmation"
    confirmed = client.post(path, headers={**boss, "If-Match": "1"})
    assert confirmed.status_code == 200, confirmed.text
    assert (confirmed.json()["isSample"], confirmed.json()["version"], confirmed.json()["name"]) == (False, 2, "Kleinmaterial")
    assert client.post(path, headers={**boss, "If-Match": "1"}).status_code == 409


def test_a_markup_is_kept_at_two_decimals_and_the_same_figure_typed_otherwise_changes_nothing(client, db_session, shop):
    """A markup typed `35.5` is the stored `35.50`: the audit row says what is stored, and a
    PATCH naming the stored figure in another spelling writes nothing."""

    dealership_id, boss = shop
    group = _post(client, f"{p.base(dealership_id)}/article-groups", {"name": "Bremsen", "markupPercent": "35.5"}, boss)
    assert group["markupPercent"] == "35.50"
    created = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_article_group", AuditEvent.action == "create")
    ).one()
    assert created.after["markupPercent"] == "35.50"

    path = f"{p.base(dealership_id)}/article-groups/{group['id']}"
    for spelling in ("35.5", "35.50", "035.5"):
        same = client.patch(path, json={"markupPercent": spelling}, headers={**boss, "If-Match": "1"})
        assert same.status_code == 200, same.text
        assert (same.json()["markupPercent"], same.json()["version"]) == ("35.50", 1), spelling
    assert db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_article_group", AuditEvent.action == "update")
    ).all() == []

    changed = client.patch(path, json={"markupPercent": "40"}, headers={**boss, "If-Match": "1"})
    assert (changed.json()["markupPercent"], changed.json()["version"]) == ("40.00", 2), changed.text
    update = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_article_group", AuditEvent.action == "update")
    ).one()
    assert (update.before["markupPercent"], update.after["markupPercent"]) == ("35.50", "40.00")


def test_a_zero_markup_carries_no_sign(client, db_session, shop):
    """`-0` is the zero the column stores: audited as `0.00`, and no change of a stored zero."""

    dealership_id, boss = shop
    group = _post(client, f"{p.base(dealership_id)}/article-groups", {"name": "Bremsen", "markupPercent": "-0"}, boss)
    assert group["markupPercent"] == "0.00"
    created = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_article_group", AuditEvent.action == "create")
    ).one()
    assert created.after["markupPercent"] == "0.00"

    path = f"{p.base(dealership_id)}/article-groups/{group['id']}"
    for spelling in ("-0", "-0.00", "0", "0.0"):
        same = client.patch(path, json={"markupPercent": spelling}, headers={**boss, "If-Match": "1"})
        assert same.status_code == 200, same.text
        assert (same.json()["markupPercent"], same.json()["version"]) == ("0.00", 1), spelling
    assert db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "parts_article_group", AuditEvent.action == "update")
    ).all() == []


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


# Finanzen is not among them: it reads Werkstatt in full, with prices (KAN-872, Anto 24.12.2026).
@pytest.mark.parametrize("roles", [{AccessRole.TECHNICIAN}, {AccessRole.SALES}])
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


def test_the_platform_tenant_has_no_parts_lists(client, db_session, monkeypatch):
    """Nexotec's own tenant is no dealer: 404 from the route's own guard — also if it were
    ever given the module, so the module gate is not what refuses here."""

    platform_id = uuid.UUID(ensure_platform_tenant(client))
    db_session.add(ModuleEntitlement(dealership_id=platform_id, module=ModuleCode.AFTERSALES))
    db_session.commit()
    staff = p.headers(client, db_session, platform_id, manager=True, user={"id": str(uuid.uuid4())})
    for path in _LISTS:
        assert client.get(f"{p.base(platform_id)}/{path}", headers=staff).status_code == 404, path
    refused = client.post(f"{p.base(platform_id)}/units", json={"name": "Stück"}, headers=staff)
    assert refused.status_code == 404, refused.text
    assert db_session.scalar(select(Unit.id).where(Unit.tenant_id == platform_id)) is None

    # The control: the same token passes every other check — only the guard stood in the way.
    monkeypatch.setattr(master_data_api, "is_platform_dealership", lambda *_: False)
    for path in _LISTS:
        assert client.get(f"{p.base(platform_id)}/{path}", headers=staff).status_code == 200, path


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
