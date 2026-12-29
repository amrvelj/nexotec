"""KAN-1873 (FR-Z-15): the absence categories in Dealer Administration: what is kept and shown, who
may do what, the Betrieb's own only, If-Match, idempotency, the audit log, samples, use."""

import datetime as dt
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.auth import AccessRole
from app.worktime.models.absence import AbsenceState
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.services import categories as service
from tests import setup_checklist_support as s
from tests.identity_support import PasswordLogin, cookie_headers
from tests.platform_tenant_support import ensure_platform_tenant
from tests.worktime_support import PIKETT, Betrieb, absence, category, headers_of

LIST = "absence-categories"


@pytest.fixture()
def betrieb(client, db_session):
    return Betrieb(client, db_session)


def _body(row: dict, **changes) -> dict:
    """A row as it was read, sent back whole."""

    return {**{key: row[key] for key in PIKETT}, **changes}


def _named(betrieb, name: str) -> dict:
    return next(row for row in betrieb.call("GET", LIST)["items"] if row["name"] == name)


def test_a_category_is_kept_shown_in_order_changed_and_removed(betrieb):
    created = betrieb.call(
        "POST", LIST, {**PIKETT, "name": "  Pikett   Abschleppdienst ", "nameTranslations": {"fr": " Piquet ", "it": " "}},
        status=201,
    )
    assert created == {**PIKETT, "id": created["id"], "isSample": False, "inUse": False, "version": 1}
    assert betrieb.call("GET", LIST)["items"][-1] == created

    path = f"{LIST}/{created['id']}"
    changed = betrieb.call("PUT", path, {**PIKETT, "colour": "blue", "sortOrder": 0, "isActive": False}, version=1)
    assert (changed["colour"], changed["isActive"], changed["version"]) == ("blue", False, 2)
    # A deactivated one stays in the list of the Verwaltung and leaves what is offered.
    assert betrieb.call("GET", LIST)["items"][0] == changed
    offered = service.list_categories(betrieb.db, dealership_id=betrieb.id, include_inactive=False)
    assert (offered[0].name, len(offered)) == ("Ferien", 10)

    betrieb.call("DELETE", path, version=1, status=409)
    betrieb.call("DELETE", path, version=2, status=204)
    assert created["id"] not in {row["id"] for row in betrieb.call("GET", LIST)["items"]}

    create, update, delete = betrieb.audits("worktime_absence_category")
    assert [row.action for row in (create, update, delete)] == ["create", "update", "delete"]
    assert create.after == {**PIKETT, "isSample": False, "seedCode": None}
    assert (update.before, update.after) == (create.after, {**create.after, "colour": "blue", "sortOrder": 0, "isActive": False})
    assert (delete.before, delete.actor_id) == (update.after, betrieb.boss_id)


def test_a_change_ends_a_sample_and_saving_it_as_it_is_does_not(betrieb):
    sickness = _named(betrieb, "Krankheit")
    path = f"{LIST}/{sickness['id']}"
    assert betrieb.call("PUT", path, _body(sickness), version=1) == sickness
    assert betrieb.audits("worktime_absence_category") == []
    changed = betrieb.call("PUT", path, _body(sickness, needsApproval=True), version=1)
    assert changed == {**sickness, "needsApproval": True, "isSample": False, "version": 2}
    # What it began as is kept.
    [update] = betrieb.audits("worktime_absence_category")
    assert (update.after["seedCode"], update.after["isSample"]) == ("sickness", False)


def test_a_confirmation_keeps_a_sample_as_the_betriebs_own_and_twice_is_once(betrieb):
    holidays = _named(betrieb, "Ferien")
    path = f"{LIST}/{holidays['id']}/confirmation"
    betrieb.call("POST", path, status=400)
    betrieb.call("POST", path, version=7, status=409)
    kept = betrieb.call("POST", path, version=1)
    assert kept == {**holidays, "isSample": False, "version": 2}
    assert betrieb.call("POST", path, version=2) == kept
    assert [row.action for row in betrieb.audits("worktime_absence_category")] == ["confirm"]


def test_the_only_kind_that_takes_holiday_days_may_be_deactivated(betrieb):
    holidays = _named(betrieb, "Ferien")
    assert not betrieb.call("PUT", f"{LIST}/{holidays['id']}", _body(holidays, isActive=False), version=1)["isActive"]


def test_a_name_stands_once_whatever_its_case(betrieb):
    betrieb.refused("POST", LIST, {**PIKETT, "name": " KRANKHEIT "}, 409, "worktime_category_name_taken")
    own = betrieb.call("POST", LIST, PIKETT, status=201)
    path = f"{LIST}/{own['id']}"
    betrieb.refused("PUT", path, {**PIKETT, "name": "unfall"}, 409, "worktime_category_name_taken", version=1)
    assert betrieb.call("PUT", path, {**PIKETT, "name": PIKETT["name"].upper()}, version=1)["version"] == 2


@pytest.mark.parametrize("state", [AbsenceState.REQUESTED, AbsenceState.WITHDRAWN])
def test_one_an_absence_names_is_deactivated_not_deleted(betrieb, state):
    row = _named(betrieb, "Ferien")
    path = f"{LIST}/{row['id']}"
    kind = betrieb.db.get(WorktimeAbsenceCategory, uuid.UUID(row["id"]))
    betrieb.db.add(absence(kind, betrieb.boss_id, dt.date(2027, 5, 6), state=state))
    betrieb.db.commit()
    assert [item["name"] for item in betrieb.call("GET", LIST)["items"] if item["inUse"]] == ["Ferien"]
    betrieb.refused("DELETE", path, None, 409, "worktime_category_in_use", version=1)
    assert betrieb.call("PUT", path, _body(row, isActive=False), version=1)["isActive"] is False


@pytest.mark.parametrize(
    "wrong",
    [
        {"name": "  "}, {"name": "x" * 81}, {"name": None}, {"colour": "pink"}, {"colour": None}, {"sortOrder": -1},
        {"sortOrder": 10_000}, {"nameTranslations": {"rm": "Piket"}}, {"nameTranslations": {"fr": "x" * 81}},
        {"nameTranslations": None}, {"diagnosis": "x"}, {"isSample": True},
    ],
)
def test_what_does_not_hold_together_is_refused(betrieb, wrong):
    betrieb.call("POST", LIST, {**PIKETT, **wrong}, status=422)


@pytest.mark.parametrize("field", sorted(PIKETT))
def test_a_field_left_out_is_refused(betrieb, field):
    without = {key: value for key, value in PIKETT.items() if key != field}
    betrieb.call("POST", LIST, without, status=422)
    kept = betrieb.call("POST", LIST, PIKETT, status=201)
    betrieb.call("PUT", f"{LIST}/{kept['id']}", without, version=1, status=422)


def test_no_role_reads_or_writes_them_and_another_betrieb_does_not_find_them(client, db_session, betrieb):
    own = betrieb.call("POST", LIST, PIKETT, status=201)
    every_role = frozenset(role for role in AccessRole if role is not AccessRole.PLATFORM_ADMIN)
    other = Betrieb(client, db_session)
    for method, path, body in (
        ("GET", LIST, None), ("POST", LIST, {**PIKETT, "name": "X"}), ("PUT", f"{LIST}/{own['id']}", PIKETT),
        ("POST", f"{LIST}/{own['id']}/confirmation", None), ("DELETE", f"{LIST}/{own['id']}", None),
    ):
        address = f"/v1/dealerships/{betrieb.id}/worktime/{path}"
        colleague = client.request(method, address, json=body, headers=headers_of(betrieb.id, roles=every_role, version=1))
        assert colleague.status_code == 403, (method, path)
        stranger = client.request(method, address, json=body, headers=headers_of(other.id, manager=True, version=1))
        assert stranger.status_code == 404, (method, path)
        if own["id"] in path:
            other.call(method, path, body, version=1, status=404)
    assert _named(betrieb, PIKETT["name"]) == own


def test_the_platform_tenant_has_none_and_gets_no_starting_set(client, db_session):
    platform_id = uuid.UUID(ensure_platform_tenant(client))
    answer = client.get(f"/v1/dealerships/{platform_id}/worktime/{LIST}", headers=headers_of(platform_id, manager=True))
    assert answer.status_code == 404
    assert db_session.query(WorktimeStartingSet).count() == 0


def test_a_change_names_the_version_it_saw_and_a_repeated_create_is_one(betrieb):
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = betrieb.call("POST", LIST, PIKETT, status=201, **key)
    assert betrieb.call("POST", LIST, PIKETT, status=201, **key) == first
    for method in ("PUT", "DELETE"):
        betrieb.call(method, f"{LIST}/{first['id']}", PIKETT, status=400)
        betrieb.call(method, f"{LIST}/{first['id']}", PIKETT, version=7, status=409)


def test_a_betrieb_being_set_up_has_them_before_activation(client, db_session, mailbox):
    dealership_id = s.pending_dealership(client, db_session)
    boss = s.manager(client, db_session, dealership_id, active=False)
    headers = cookie_headers(PasswordLogin(client, mailbox).session_cookie(boss))
    address = f"/v1/dealerships/{dealership_id}/worktime/{LIST}"
    assert len(client.get(address, headers=headers).json()["items"]) == 10
    assert client.post(address, json=PIKETT, headers=headers).status_code == 201


@pytest.mark.parametrize(
    ("first", "second", "constraint"),
    [
        ({}, {"name": "PIKETT"}, "uq_worktime_absence_category_tenant_name"),
        ({"seed_code": "a"}, {"name": "B", "seed_code": "a"}, "uq_worktime_absence_category_tenant_seed_code"),
        ({}, {"name": "B", "is_sample": True}, "ck_worktime_absence_category_sample_has_seed"),
    ],
)
def test_what_the_table_itself_refuses(db_session, first, second, constraint):
    tenant, other = uuid.uuid4(), uuid.uuid4()
    db_session.add_all([category(tenant, **first), category(other, **first)])
    db_session.flush()
    db_session.add(category(tenant, **second))
    with pytest.raises(IntegrityError, match=constraint):
        db_session.flush()


def test_the_rows_carry_who_wrote_them(betrieb):
    own = betrieb.call("POST", LIST, PIKETT, status=201)
    row = betrieb.db.get(WorktimeAbsenceCategory, uuid.UUID(own["id"]))
    assert (row.created_by, row.updated_by, row.tenant_id) == (betrieb.boss_id, betrieb.boss_id, betrieb.id)
    copied = betrieb.db.get(WorktimeAbsenceCategory, uuid.UUID(_named(betrieb, "Ferien")["id"]))
    assert (copied.created_by, copied.updated_by) == (None, None)
