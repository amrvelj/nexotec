"""KAN-1872: the Betrieb's fixed breaks and pattern templates in Dealer Administration (FR-Z-08,
FR-Z-13): what is stored and shown, who may do what, the Betrieb's own data only, If-Match,
idempotency, the audit log, the one full week, and a Betrieb still being set up."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.platform.organisation.models.dealership import Location
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay
from app.worktime.services import templates as service
from app.worktime.services.locks import lock_settings
from app.worktime.services.weeks import DayHours
from tests import setup_checklist_support as s
from tests.identity_support import PasswordLogin, cookie_headers, create_dealership
from tests.platform_tenant_support import ensure_platform_tenant
from tests.postgres_only import ROW_LOCKS
from tests.token_support import dealer_group_of
from tests.worktime_support import HOURS as DAY

ZNUENI = {
    "name": "Znüni", "startsAt": "09:00", "endsAt": "09:20", "weekdays": [1, 2, 3, 4, 5], "locationId": None,
    "countsAsWorkingTime": False,
}
HOURS = {"startsAt": "07:30", "endsAt": "12:00", "secondStartsAt": "13:00", "secondEndsAt": "17:00"}
FULL = {
    "name": "Werkstatt Vollzeit", "stamps": True, "twoWeeks": False, "isFullTime": True,
    "days": [{"weekday": weekday, **HOURS} for weekday in range(1, 6)],
}


def _headers(dealership_id, *, roles=frozenset(), manager=False, version=None, user_id=None) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id or uuid.uuid4(),
        tenant_id=dealership_id,
        group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles),
        is_dealer_manager=manager,
    )
    return {"Authorization": f"Bearer {token}", **({"If-Match": str(version)} if version is not None else {})}


class Betrieb:
    def __init__(self, client, db):
        self.client, self.db = client, db
        self.id = uuid.UUID(create_dealership(client))
        self.boss_id = uuid.UUID(s.manager(client, db, self.id)["id"])
        self.seat = db.scalar(select(Location.id).where(Location.tenant_id == self.id))

    def call(self, method, path, body=None, *, version=None, status=200, **headers):
        response = self.client.request(
            method, f"/v1/dealerships/{self.id}/worktime/{path}", json=body,
            headers={**_headers(self.id, manager=True, version=version, user_id=self.boss_id), **headers},
        )
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    def refused(self, method, path, body, status, reason, **kw):
        details = self.call(method, path, body, status=status, **kw)["error"]["details"]
        assert details["reason"] == reason
        return details

    def audits(self, entity_type):
        self.db.expire_all()
        return list(
            self.db.scalars(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == self.id, AuditEvent.entity_type == entity_type)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            )
        )


@pytest.fixture()
def betrieb(client, db_session):
    return Betrieb(client, db_session)


# --- breaks ----------------------------------------------------------------------------------


def test_a_break_is_kept_shown_in_the_days_order_changed_and_removed(betrieb):
    midday = {**ZNUENI, "name": "  Mittag   Werkstatt ", "startsAt": "12:00", "endsAt": "13:00", "weekdays": [6, 1],
              "locationId": str(betrieb.seat), "countsAsWorkingTime": True}
    created = betrieb.call("POST", "breaks", midday, status=201)
    znueni = betrieb.call("POST", "breaks", ZNUENI, status=201)
    assert znueni == {**ZNUENI, "id": znueni["id"], "startsAt": "09:00:00", "endsAt": "09:20:00", "minutes": 20,
                      "locationLabel": None, "version": 1}
    label = betrieb.db.get(Location, betrieb.seat).name
    assert (created["name"], created["weekdays"], created["minutes"]) == ("Mittag Werkstatt", [1, 6], 60)
    assert (created["locationLabel"], created["countsAsWorkingTime"]) == (label, True)
    assert betrieb.call("GET", "breaks")["items"] == [znueni, created]

    everywhere = betrieb.call("PUT", f"breaks/{created['id']}", {**midday, "locationId": None}, version=1)
    assert (everywhere["locationId"], everywhere["locationLabel"], everywhere["version"]) == (None, None, 2)
    betrieb.call("DELETE", f"breaks/{created['id']}", version=1, status=409)
    betrieb.call("DELETE", f"breaks/{created['id']}", version=2, status=204)
    assert betrieb.call("GET", "breaks")["items"] == [znueni]

    first, _, update, delete = betrieb.audits("worktime_break")
    assert [row.action for row in (first, update, delete)] == ["create", "update", "delete"]
    assert first.after == {"name": "Mittag Werkstatt", "startsAt": "12:00", "endsAt": "13:00", "weekdays": [1, 6],
                           "locationId": str(betrieb.seat), "countsAsWorkingTime": True}
    assert (update.before, update.after) == (first.after, {**first.after, "locationId": None})
    assert (delete.before, delete.actor_id) == (update.after, betrieb.boss_id)


def test_a_break_saved_as_it_is_writes_nothing(betrieb):
    created = betrieb.call("POST", "breaks", ZNUENI, status=201)
    assert betrieb.call("PUT", f"breaks/{created['id']}", ZNUENI, version=1) == created
    assert len(betrieb.audits("worktime_break")) == 1


@pytest.mark.parametrize(
    "wrong",
    [
        {"startsAt": "09:20", "endsAt": "09:00"},
        {"startsAt": "09:00", "endsAt": "09:00"},
        {"startsAt": "09:00:30"},
        {"startsAt": "09:00+01:00"},
        {"weekdays": []},
        {"weekdays": [1, 1]},
        {"weekdays": [0]},
        {"weekdays": [8]},
    ],
)
def test_a_break_that_does_not_hold_together_is_refused_on_create_and_change(betrieb, wrong):
    betrieb.refused("POST", "breaks", {**ZNUENI, **wrong}, 422, "worktime_break_invalid")
    kept = betrieb.call("POST", "breaks", ZNUENI, status=201)
    betrieb.refused("PUT", f"breaks/{kept['id']}", {**ZNUENI, **wrong}, 422, "worktime_break_invalid", version=1)
    assert betrieb.call("GET", "breaks")["items"] == [kept]


def test_a_break_needs_a_name_and_takes_no_unknown_field(betrieb):
    betrieb.call("POST", "breaks", {**ZNUENI, "name": "  "}, status=422)
    betrieb.call("POST", "breaks", {**ZNUENI, "minutes": 20}, status=422)


def test_a_breaks_location_is_one_of_the_betriebs(client, db_session, betrieb):
    other = Betrieb(client, db_session)
    for foreign in (other.seat, uuid.uuid4()):
        body = {**ZNUENI, "locationId": str(foreign)}
        betrieb.refused("POST", "breaks", body, 422, "unknown_location")
    kept = betrieb.call("POST", "breaks", ZNUENI, status=201)
    betrieb.refused(
        "PUT", f"breaks/{kept['id']}", {**ZNUENI, "locationId": str(other.seat)}, 422, "unknown_location", version=1
    )


# --- templates ---------------------------------------------------------------------------------


def test_a_template_says_what_its_week_comes_to_less_the_breaks_that_hold_everywhere(betrieb):
    for body in (
        ZNUENI,
        {**ZNUENI, "name": "Zvieri", "startsAt": "15:00", "endsAt": "15:10", "countsAsWorkingTime": True},
        {**ZNUENI, "name": "Nur hier", "startsAt": "16:00", "endsAt": "16:30", "locationId": str(betrieb.seat)},
    ):
        betrieb.call("POST", "breaks", body, status=201)
    full = betrieb.call("POST", "templates", FULL, status=201)
    part = betrieb.call("POST", "templates", {**FULL, "name": "Büro 80 %", "isFullTime": False, "days": FULL["days"][:4]},
                        status=201)
    assert (full["weekMinutes"], part["weekMinutes"]) == (40 * 60 + 50, 32 * 60 + 40)
    assert full["days"][0] == {"week": 1, "weekday": 1, "startsAt": "07:30:00", "endsAt": "12:00:00",
                               "secondStartsAt": "13:00:00", "secondEndsAt": "17:00:00"}
    # The full week first, then by name.
    early = betrieb.call("POST", "templates", {**FULL, "name": "Aushilfe", "isFullTime": False}, status=201)
    assert betrieb.call("GET", "templates")["items"] == [full, early, part]


def test_a_two_week_template_shows_the_average(betrieb):
    days = [{"week": 1, "weekday": 5, **HOURS}, {"week": 2, "weekday": 6, "startsAt": "08:00", "endsAt": "12:00"}]
    body = {**FULL, "twoWeeks": True, "days": days}
    created = betrieb.call("POST", "templates", body, status=201)
    assert (created["weekMinutes"], [(d["week"], d["weekday"]) for d in created["days"]]) == (375, [(1, 5), (2, 6)])
    details = betrieb.refused(
        "PUT", f"templates/{created['id']}", {**body, "twoWeeks": False}, 422, "worktime_pattern_invalid", version=1
    )
    assert (details["week"], details["weekday"]) == (2, 6)


def test_the_full_week_moves_to_the_template_that_is_given_it(betrieb):
    first = betrieb.call("POST", "templates", FULL, status=201)
    second = betrieb.call("POST", "templates", {**FULL, "name": "Büro"}, status=201)
    held = {row["id"]: (row["isFullTime"], row["version"]) for row in betrieb.call("GET", "templates")["items"]}
    assert held == {first["id"]: (False, 2), second["id"]: (True, 1)}

    back = betrieb.call("PUT", f"templates/{first['id']}", FULL, version=2)
    assert (back["isFullTime"], back["version"]) == (True, 3)
    held = {row["id"]: (row["isFullTime"], row["version"]) for row in betrieb.call("GET", "templates")["items"]}
    assert held == {first["id"]: (True, 3), second["id"]: (False, 2)}
    # Whoever had it open is told, and the row nobody named left its trace.
    betrieb.call("PUT", f"templates/{second['id']}", {**FULL, "name": "Büro"}, version=1, status=409)
    taken_off = [row for row in betrieb.audits("worktime_template") if row.action == "update" and not row.after["isFullTime"]]
    assert [(str(row.entity_id), row.before["isFullTime"]) for row in taken_off] == [
        (first["id"], True), (second["id"], True)
    ]
    # It may also be given up.
    betrieb.call("PUT", f"templates/{first['id']}", {**FULL, "isFullTime": False}, version=3)
    assert not any(row["isFullTime"] for row in betrieb.call("GET", "templates")["items"])


def test_the_full_week_of_another_betrieb_stays(client, db_session, betrieb):
    other = Betrieb(client, db_session)
    kept = other.call("POST", "templates", FULL, status=201)
    betrieb.call("POST", "templates", FULL, status=201)
    assert other.call("GET", "templates")["items"] == [kept]


def test_a_full_week_has_a_working_day_and_another_template_may_have_none(betrieb):
    betrieb.refused("POST", "templates", {**FULL, "days": []}, 422, "worktime_full_week_empty")
    none = betrieb.call("POST", "templates", {**FULL, "days": [], "isFullTime": False}, status=201)
    assert (none["days"], none["weekMinutes"]) == ([], 0)
    betrieb.refused(
        "PUT", f"templates/{none['id']}", {**FULL, "days": []}, 422, "worktime_full_week_empty", version=1
    )


def test_a_name_stands_once_whatever_its_case(betrieb):
    betrieb.call("POST", "templates", {**FULL, "name": "Büro"}, status=201)
    betrieb.refused("POST", "templates", {**FULL, "name": " BÜRO "}, 409, "worktime_name_taken")
    other = betrieb.call("POST", "templates", {**FULL, "name": "Lager"}, status=201)
    betrieb.refused("PUT", f"templates/{other['id']}", {**FULL, "name": "büro"}, 409, "worktime_name_taken", version=1)
    # Its own name in another case is no clash, and the folded key follows a new name.
    renamed = betrieb.call("PUT", f"templates/{other['id']}", {**FULL, "name": "LAGER 2"}, version=1)
    assert renamed["name"] == "LAGER 2"
    betrieb.refused("POST", "templates", {**FULL, "name": "lager 2"}, 409, "worktime_name_taken")
    betrieb.call("PUT", f"templates/{other['id']}", {**FULL, "name": "Lager 2"}, version=2)


def test_a_template_is_replaced_as_a_whole_audited_and_removed_with_its_days(betrieb):
    created = betrieb.call("POST", "templates", FULL, status=201)
    assert betrieb.call("PUT", f"templates/{created['id']}", FULL, version=1) == created
    shorter = betrieb.call(
        "PUT", f"templates/{created['id']}",
        {**FULL, "stamps": False, "days": [{"weekday": 2, "startsAt": "08:00", "endsAt": "12:00"}]}, version=1,
    )
    assert (shorter["version"], shorter["stamps"], shorter["weekMinutes"]) == (2, False, 240)
    assert [day["weekday"] for day in shorter["days"]] == [2]
    betrieb.call("DELETE", f"templates/{created['id']}", version=1, status=409)
    betrieb.call("DELETE", f"templates/{created['id']}", version=2, status=204)
    assert betrieb.call("GET", "templates")["items"] == []
    assert betrieb.db.scalar(select(func.count()).select_from(WorktimeTemplateDay)) == 0

    create, update, delete = betrieb.audits("worktime_template")
    assert (create.action, update.action, delete.action) == ("create", "update", "delete")
    assert (len(update.before["days"]), update.after["days"]) == (
        5,
        [{"week": 1, "weekday": 2, "startsAt": "08:00", "endsAt": "12:00", "secondStartsAt": None, "secondEndsAt": None}],
    )
    assert (update.before, delete.before) == (create.after, update.after)


# --- who may do what -----------------------------------------------------------------------------


def _requests(betrieb):
    a_break = betrieb.call("POST", "breaks", ZNUENI, status=201)
    template = betrieb.call("POST", "templates", FULL, status=201)
    return [
        ("GET", "breaks", None), ("POST", "breaks", ZNUENI), ("PUT", f"breaks/{a_break['id']}", ZNUENI),
        ("DELETE", f"breaks/{a_break['id']}", None),
        ("GET", "templates", None), ("POST", "templates", {**FULL, "name": "X"}),
        ("PUT", f"templates/{template['id']}", FULL), ("DELETE", f"templates/{template['id']}", None),
    ]


def test_no_role_reads_or_writes_them_and_another_betrieb_does_not_find_them(client, db_session, betrieb):
    every_role = frozenset(role for role in AccessRole if role is not AccessRole.PLATFORM_ADMIN)
    other = Betrieb(client, db_session)
    for method, path, body in _requests(betrieb):
        address = f"/v1/dealerships/{betrieb.id}/worktime/{path}"
        colleague = client.request(method, address, json=body, headers=_headers(betrieb.id, roles=every_role, version=1))
        assert colleague.status_code == 403, (method, path)
        stranger = client.request(method, address, json=body, headers=_headers(other.id, manager=True, version=1))
        assert stranger.status_code == 404, (method, path)
        if "/" in path:  # somebody else's id under one's own path
            other.call(method, path, body, version=1, status=404)
    assert len(betrieb.call("GET", "breaks")["items"]) == len(betrieb.call("GET", "templates")["items"]) == 1


def test_the_platform_tenant_has_none(client, db_session):
    platform_id = uuid.UUID(ensure_platform_tenant(client))
    for path in ("breaks", "templates"):
        answer = client.get(f"/v1/dealerships/{platform_id}/worktime/{path}", headers=_headers(platform_id, manager=True))
        assert answer.status_code == 404


def test_a_change_names_the_version_it_saw_and_a_repeated_create_is_one(betrieb):
    key = {"Idempotency-Key": str(uuid.uuid4())}
    for path, body in (("breaks", ZNUENI), ("templates", FULL)):
        first = betrieb.call("POST", path, body, status=201, **key)
        assert betrieb.call("POST", path, body, status=201, **key) == first
        assert len(betrieb.call("GET", path)["items"]) == 1
        for method in ("PUT", "DELETE"):
            betrieb.call(method, f"{path}/{first['id']}", body, status=400)
            betrieb.call(method, f"{path}/{first['id']}", body, version=7, status=409)
        key = {"Idempotency-Key": str(uuid.uuid4())}


def test_a_betrieb_being_set_up_enters_them_before_activation(client, db_session, mailbox):
    dealership_id = s.pending_dealership(client, db_session)
    boss = s.manager(client, db_session, dealership_id, active=False)
    headers = cookie_headers(PasswordLogin(client, mailbox).session_cookie(boss))
    assert client.get("/v1/contacts", headers=headers).status_code == 404
    for path, body in (("breaks", ZNUENI), ("templates", FULL)):
        address = f"/v1/dealerships/{dealership_id}/worktime/{path}"
        assert client.post(address, json=body, headers=headers).status_code == 201
        assert len(client.get(address, headers=headers).json()["items"]) == 1


# --- two managers at once --------------------------------------------------------------------------


@ROW_LOCKS
def test_two_managers_giving_the_full_week_at_once_leave_one(client, db_session, engine, betrieb):
    """The second waits for the first and then takes the mark off its template, instead of failing
    on the partial unique index."""

    new_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    days = [DayHours(weekday=weekday, **DAY) for weekday in range(1, 6)]

    def create(db, name):
        entry = service.TemplateEntry(name=name, stamps=True, two_weeks=False, is_full_time=True, days=days)
        service.create_template(db, dealership_id=betrieb.id, actor_id=None, entry=entry)
        db.commit()

    def second():
        with new_session() as db:
            create(db, "Zweite")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with new_session() as db:
            lock_settings(db, betrieb.id)
            waiting = pool.submit(second)
            with pytest.raises(TimeoutError):  # held by the lock
                waiting.result(timeout=1)
            create(db, "Erste")
        waiting.result(timeout=20)
    db_session.expire_all()
    held = dict(db_session.execute(select(WorktimeTemplate.name, WorktimeTemplate.is_full_time)).all())
    assert held == {"Erste": False, "Zweite": True}


def test_the_rows_carry_who_wrote_them(betrieb):
    betrieb.call("POST", "breaks", ZNUENI, status=201)
    row = betrieb.db.scalar(select(WorktimeBreak))
    assert (row.created_by, row.updated_by, row.tenant_id) == (betrieb.boss_id, betrieb.boss_id, betrieb.id)
