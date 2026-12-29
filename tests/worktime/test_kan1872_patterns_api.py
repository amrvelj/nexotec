"""KAN-1872: a person's working patterns (FR-Z-12): valid from a day, never changed backwards, the
earlier ones kept; who reads and who writes; If-Match on the person; and the fact
`worktime.pattern.changed` with the person's whole state."""

import datetime as dt
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.auth import AccessRole
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.user import User, UserStatus
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.services import patterns as service
from app.worktime.services.weeks import DayHours
from tests.platform_tenant_support import ensure_platform_tenant
from tests.postgres_only import ROW_LOCKS
from tests.worktime_support import DAY_JSON, FULL, HOURS, Betrieb, headers_of

TODAY = dt.date(2027, 1, 6)  # a Wednesday
FIVE = [{"weekday": weekday, **DAY_JSON} for weekday in range(1, 6)]


def pattern(valid_from="2027-01-06", **fields):
    return {"validFrom": valid_from, "stamps": True, "twoWeeks": False, "templateId": None, "days": FIVE, **fields}


class Garage(Betrieb):
    def __init__(self, client, db):
        super().__init__(client, db)
        self.sandra = self.employee("Sandra", "Meier")
        self.path = f"people/{self.sandra}/patterns"

    def add(self, version, valid_from="2027-01-06", **fields):
        return self.call("POST", self.path, pattern(valid_from, **fields), version=version, status=201)

    def facts(self):
        self.db.expire_all()
        return list(
            self.db.scalars(
                select(OutboxMessage)
                .where(OutboxMessage.event_type == "worktime.pattern.changed", OutboxMessage.tenant_id == self.id)
                .order_by(OutboxMessage.created_at, OutboxMessage.id)
            )
        )


@pytest.fixture()
def garage(client, db_session, monkeypatch):
    monkeypatch.setattr(service, "today", lambda: TODAY)
    return Garage(client, db_session)


def _days(*rows):
    return [(row["validFrom"], row["validTo"], row["mayChange"]) for row in rows]


# --- valid from a day ----------------------------------------------------------------------------


def test_each_pattern_holds_until_the_next_one_starts(garage):
    garage.add(0, "2024-03-01")
    garage.add(1, "2027-01-06", days=FIVE[:4])
    garage.add(2, "2027-03-01", days=[])
    found = garage.add(3, "2027-02-01", stamps=False)

    assert found == garage.call("GET", garage.path)
    assert found["version"] == 4
    assert _days(found["current"]) == [("2027-01-06", "2027-01-31", True)]
    assert _days(*found["upcoming"]) == [("2027-02-01", "2027-02-28", True), ("2027-03-01", None, True)]
    assert _days(*found["earlier"]) == [("2024-03-01", "2027-01-05", False)]
    assert (len(found["current"]["days"]), found["upcoming"][0]["stamps"], found["upcoming"][1]["days"]) == (4, False, [])
    assert found["current"]["weekOneStartsOn"] == "2027-01-04"
    assert found["current"]["days"][0] == {
        "week": 1, "weekday": 1, "startsAt": "07:30:00", "endsAt": "12:00:00", "secondStartsAt": "13:00:00",
        "secondEndsAt": "17:00:00", "targetMinutes": 510,
    }


def test_earlier_patterns_come_latest_first_and_none_is_lost(garage, monkeypatch):
    garage.add(0, "2024-03-01")
    for version, day in enumerate((TODAY, dt.date(2027, 2, 1), dt.date(2027, 3, 1)), start=1):
        monkeypatch.setattr(service, "today", lambda day=day: day)
        garage.add(version, day.isoformat())
    found = garage.call("GET", garage.path)
    assert _days(found["current"], *found["earlier"]) == [
        ("2027-03-01", None, True), ("2027-02-01", "2027-02-28", False), ("2027-01-06", "2027-01-31", False),
        ("2024-03-01", "2027-01-05", False),
    ]


def test_the_first_may_start_any_day_and_a_further_one_today_or_later(garage):
    garage.add(0, "2020-01-01")
    refused = garage.refused("POST", garage.path, pattern("2027-01-05"), 422, "worktime_pattern_starts_before_today",
                             version=1)
    assert refused["validFrom"] == "2027-01-05"
    garage.refused("POST", garage.path, pattern("2020-01-01"), 409, "worktime_pattern_date_taken", version=1)
    garage.add(1, "2027-01-06")
    garage.refused("POST", garage.path, pattern("2027-01-06"), 409, "worktime_pattern_date_taken", version=2)
    assert len(garage.facts()) == 2


def test_one_that_started_before_today_is_never_changed_or_removed(garage):
    started = garage.add(0, "2027-01-05")["current"]
    address = f"{garage.path}/{started['id']}"
    garage.refused("PUT", address, pattern("2027-01-06", days=[]), 409, "worktime_pattern_frozen", version=1)
    garage.refused("DELETE", address, None, 409, "worktime_pattern_frozen", version=1)
    found = garage.call("GET", garage.path)
    assert (found["version"], found["current"]) == (1, started)


def test_one_that_starts_today_or_later_is_changed_and_moved(garage):
    garage.add(0, "2026-01-01")
    today = garage.add(1, "2027-01-06")["current"]
    later = garage.add(2, "2027-02-01")["upcoming"][0]
    changed = garage.call("PUT", f"{garage.path}/{today['id']}", pattern(days=FIVE[:4]), version=3)
    assert (changed["version"], changed["current"]["id"], len(changed["current"]["days"])) == (4, today["id"], 4)
    address = f"{garage.path}/{later['id']}"
    garage.refused("PUT", address, pattern("2027-01-06"), 409, "worktime_pattern_date_taken", version=4)
    garage.refused("PUT", address, pattern("2027-01-05"), 422, "worktime_pattern_starts_before_today", version=4)
    moved = garage.call("PUT", address, pattern("2027-01-20"), version=4)
    assert (moved["upcoming"][0]["validFrom"], moved["current"]["validTo"]) == ("2027-01-20", "2027-01-19")


def test_the_only_one_may_still_be_moved_back(garage):
    only = garage.add(0, "2027-02-01")["upcoming"][0]
    moved = garage.call("PUT", f"{garage.path}/{only['id']}", pattern("2026-05-01"), version=1)
    assert _days(moved["current"]) == [("2026-05-01", None, False)]


def test_removing_one_lets_the_one_before_it_hold_on(garage):
    garage.add(0, "2026-01-01")
    later = garage.add(1, "2027-02-01")["upcoming"][0]
    left = garage.call("DELETE", f"{garage.path}/{later['id']}", version=2)
    assert (left["version"], left["upcoming"], _days(left["current"])) == (3, [], [("2026-01-01", None, False)])
    assert garage.db.scalar(select(func.count()).select_from(WorktimePatternDay)) == 5


def test_removing_the_only_one_leaves_the_hours_unknown_and_the_version_counting(garage):
    only = garage.add(0, "2027-02-01")["upcoming"][0]
    left = garage.call("DELETE", f"{garage.path}/{only['id']}", version=1)
    assert (left["version"], left["current"], left["upcoming"]) == (2, None, [])
    assert garage.facts()[-1].payload == {"userId": str(garage.sandra), "version": 2, "patterns": []}
    garage.add(2)


def test_saving_what_is_stored_writes_nothing(garage):
    kept = garage.add(0)
    same = garage.call("PUT", f"{garage.path}/{kept['current']['id']}", pattern(days=FIVE[::-1]), version=1)
    assert (same, len(garage.facts()), len(garage.audits("worktime_person"))) == (kept, 1, 1)


@pytest.mark.parametrize(
    "wrong",
    [
        {"days": [{**FIVE[0], "startsAt": "12:00"}]},
        {"days": [{**FIVE[0], "startsAt": "07:30:15"}]},
        {"days": [{**FIVE[0], "secondStartsAt": "11:00"}]},
        {"days": [{**FIVE[0], "secondStartsAt": "12:00"}]},
        {"days": [{**FIVE[0], "secondEndsAt": None}]},
        {"days": [{**FIVE[0], "secondEndsAt": "13:00"}]},
        {"days": [FIVE[0], FIVE[0]]},
        {"days": [{**FIVE[0], "weekday": 8}]},
        {"days": [{**FIVE[0], "week": 2}]},
        {"days": [{**FIVE[0], "week": 3}], "twoWeeks": True},
    ],
)
def test_hours_that_do_not_hold_together_are_refused_on_create_and_change(garage, wrong):
    garage.refused("POST", garage.path, pattern(**wrong), 422, "worktime_pattern_invalid", version=0)
    kept = garage.add(0)["current"]
    garage.refused("PUT", f"{garage.path}/{kept['id']}", pattern(**wrong), 422, "worktime_pattern_invalid", version=1)
    assert garage.call("GET", garage.path)["current"] == kept


def test_a_second_week(garage):
    saturday = {"week": 2, "weekday": 6, "startsAt": "08:00", "endsAt": "12:00"}
    current = garage.add(0, twoWeeks=True, days=[saturday, FIVE[0]])["current"]
    assert (current["twoWeeks"], current["weekMinutes"]) == (True, (510 + 240) // 2)
    assert [(day["week"], day["weekday"], day["targetMinutes"]) for day in current["days"]] == [(1, 1, 510), (2, 6, 240)]


def test_a_pattern_says_whether_it_has_two_weeks(garage):
    """Left out, a PUT would make one week of two."""

    saturday = {**FIVE[0], "week": 2, "weekday": 6}
    body = pattern("2027-02-01", twoWeeks=True, days=[FIVE[0], saturday])
    without = {key: value for key, value in body.items() if key != "twoWeeks"}
    garage.call("POST", garage.path, without, version=0, status=422)
    kept = garage.call("POST", garage.path, body, version=0, status=201)
    address = f"{garage.path}/{kept['upcoming'][0]['id']}"
    garage.call("PUT", address, {**without, "days": [FIVE[0]]}, version=1, status=422)
    assert garage.call("GET", garage.path) == kept


# --- the template a pattern came from ---------------------------------------------------------------


def test_the_template_is_copied_by_name_with_whether_it_was_adapted(garage):
    template = garage.call("POST", "templates", FULL, status=201)
    given = garage.add(0, templateId=template["id"])["current"]
    assert (given["templateName"], given["templateAdapted"]) == ("Werkstatt Vollzeit", False)
    address = f"{garage.path}/{given['id']}"
    # Whoever changes it later sends no template: the name stays, the change is marked.
    moved = garage.call("PUT", address, pattern("2027-01-07"), version=1)["upcoming"][0]
    assert (moved["templateName"], moved["templateAdapted"]) == ("Werkstatt Vollzeit", False)
    adapted = garage.call("PUT", address, pattern("2027-01-07", days=FIVE[:4]), version=2)["upcoming"][0]
    assert (adapted["templateName"], adapted["templateAdapted"]) == ("Werkstatt Vollzeit", True)
    again = garage.call("PUT", address, pattern("2027-01-07", templateId=template["id"]), version=3)["upcoming"][0]
    assert again["templateAdapted"] is False
    # The pattern is a copy: the template may go.
    garage.call("DELETE", f"templates/{template['id']}", version=1, status=204)
    assert garage.call("GET", garage.path)["upcoming"][0]["templateName"] == "Werkstatt Vollzeit"


@pytest.mark.parametrize("other", [{"days": FIVE[:4]}, {"stamps": False}, {"twoWeeks": True}])
def test_a_pattern_that_differs_from_its_template_from_the_start_is_adapted(garage, other):
    template = garage.call("POST", "templates", FULL, status=201)
    given = garage.add(0, templateId=template["id"], **other)["current"]
    assert (given["templateName"], given["templateAdapted"]) == ("Werkstatt Vollzeit", True)


def test_a_template_that_is_gone_or_another_betriebs_is_refused(client, db_session, garage):
    foreign = Betrieb(client, db_session).call("POST", "templates", FULL, status=201)
    for template_id in (foreign["id"], str(uuid.uuid4())):
        garage.refused(
            "POST", garage.path, pattern(templateId=template_id), 422, "worktime_template_unknown", version=0
        )
    assert garage.db.scalar(select(func.count()).select_from(WorktimePerson)) == 0


# --- the fact and the audit log ---------------------------------------------------------------------


def test_the_fact_states_the_persons_whole_state(garage):
    garage.add(0, "2026-01-01", days=[FIVE[0]])
    garage.add(1, "2027-02-03", stamps=False, twoWeeks=True, days=[
        {"week": 2, "weekday": 6, "startsAt": "08:00", "endsAt": "12:00"}, FIVE[1],
    ])
    first, second = garage.facts()
    person = garage.db.scalar(select(WorktimePerson))
    assert {(f.producer, f.aggregate_type, f.aggregate_id, f.tenant_id) for f in (first, second)} == {
        ("worktime", "person", person.id, garage.id)
    }
    monday = {"week": 1, "weekday": 1, "startsAt": "07:30:00", "endsAt": "12:00:00", "secondStartsAt": "13:00:00",
              "secondEndsAt": "17:00:00"}
    oldest = {"validFrom": "2026-01-01", "weekOneStartsOn": "2025-12-29", "twoWeeks": False, "days": [monday]}
    assert first.payload == {"userId": str(garage.sandra), "version": 1, "patterns": [oldest]}
    assert second.payload == {
        "userId": str(garage.sandra),
        "version": 2,
        "patterns": [
            oldest,
            {
                "validFrom": "2027-02-03", "weekOneStartsOn": "2027-02-01", "twoWeeks": True,
                "days": [
                    {**monday, "weekday": 2},
                    {"week": 2, "weekday": 6, "startsAt": "08:00:00", "endsAt": "12:00:00", "secondStartsAt": None,
                     "secondEndsAt": None},
                ],
            },
        ],
    }


def test_the_fact_and_the_write_land_together_or_not_at_all(garage, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("no outbox")

    monkeypatch.setattr("app.worktime.services.pattern_facts.publish", broken)
    with pytest.raises(RuntimeError, match="no outbox"):
        garage.add(0)
    garage.db.rollback()
    for model in (WorktimePerson, WorktimePattern, WorktimePatternDay):
        assert garage.db.scalar(select(func.count()).select_from(model)) == 0


def test_every_write_is_audited_on_the_person(garage):
    kept = garage.add(0)["current"]
    garage.call("PUT", f"{garage.path}/{kept['id']}", pattern(stamps=False), version=1)
    garage.call("DELETE", f"{garage.path}/{kept['id']}", version=2)
    create, update, delete = garage.audits("worktime_person")
    person = garage.db.scalar(select(WorktimePerson))
    assert [(r.action, r.actor_id, r.entity_id) for r in (create, update, delete)] == [
        (action, garage.boss_id, person.id) for action in ("create", "update", "delete")
    ]
    assert {k: v for k, v in create.after.items() if k != "days"} == {
        "userId": str(garage.sandra), "validFrom": "2027-01-06", "stamps": True, "twoWeeks": False,
        "templateName": None, "templateAdapted": False,
    }
    assert (update.before, update.after) == (create.after, {**create.after, "stamps": False})
    assert (delete.before, delete.after) == (update.after, None)


# --- who may read and write --------------------------------------------------------------------------


def _get(client, garage, *, user_id=None, tenant=None, **kw):
    address = f"/v1/dealerships/{garage.id}/worktime/{garage.path}"
    return client.get(address, headers=headers_of(tenant or garage.id, user_id=user_id, **kw))


EVERY_ROLE = frozenset(role for role in AccessRole if role is not AccessRole.PLATFORM_ADMIN)


def test_the_manager_the_person_and_the_superior_read_and_nobody_else(client, garage):
    garage.add(0)
    superior = garage.employee("Peter", "Keller")
    garage.db.get(User, garage.sandra).line_manager_user_id = superior
    garage.db.commit()
    technician = {"roles": {AccessRole.TECHNICIAN}}
    assert _get(client, garage, user_id=garage.sandra, **technician).json()["userLabel"] == "Sandra Meier"
    assert _get(client, garage, user_id=superior, **technician).status_code == 200
    assert _get(client, garage, manager=True).status_code == 200
    colleague = garage.employee("Max", "Muster")
    assert _get(client, garage, user_id=colleague, roles=EVERY_ROLE).status_code == 403
    # The other way round the superior's hours stay closed to her, and an id that names nobody
    # answers the colleague the same.
    for whom in (superior, uuid.uuid4()):
        address = f"/v1/dealerships/{garage.id}/worktime/people/{whom}/patterns"
        assert client.get(address, headers=headers_of(garage.id, user_id=garage.sandra)).status_code == 403


def test_only_the_manager_writes(client, garage):
    kept = garage.add(0, "2027-02-01")["upcoming"][0]
    superior = garage.employee("Peter", "Keller")
    garage.db.get(User, garage.sandra).line_manager_user_id = superior
    garage.db.commit()
    address = f"/v1/dealerships/{garage.id}/worktime/{garage.path}"
    for user_id in (garage.sandra, superior):
        headers = headers_of(garage.id, user_id=user_id, roles=EVERY_ROLE, version=1)
        assert client.post(address, json=pattern(), headers=headers).status_code == 403
        assert client.put(f"{address}/{kept['id']}", json=pattern(), headers=headers).status_code == 403
        assert client.delete(f"{address}/{kept['id']}", headers=headers).status_code == 403
    assert garage.call("GET", garage.path)["version"] == 1


def test_another_betrieb_finds_nothing(client, db_session, garage):
    kept = garage.add(0, "2027-02-01")["upcoming"][0]
    other = Garage(client, db_session)
    assert _get(client, garage, tenant=other.id, manager=True).status_code == 404
    # Under one's own path: the person belongs to another Betrieb, the pattern to another person.
    other.call("GET", garage.path, status=404)
    other.refused("POST", garage.path, pattern(), 422, "worktime_person_not_in_dealership", version=0)
    other.refused("POST", f"people/{uuid.uuid4()}/patterns", pattern(), 422, "worktime_person_not_in_dealership", version=0)
    other.add(0, "2027-02-01")
    for path in (garage.path, other.path):
        other.call("PUT", f"{path}/{kept['id']}", pattern(), version=1, status=404)
        other.call("DELETE", f"{path}/{kept['id']}", version=1, status=404)
    assert garage.call("GET", garage.path)["upcoming"] == [kept]


def test_the_platform_tenant_has_none(client, db_session, garage):
    platform_id = uuid.UUID(ensure_platform_tenant(client))
    address = f"/v1/dealerships/{platform_id}/worktime/{garage.path}"
    assert client.get(address, headers=headers_of(platform_id, manager=True)).status_code == 404


def test_a_member_from_a_sister_betrieb_has_hours_of_their_own_here(client, db_session, garage):
    """Z-RULE-6: two Betriebe, two patterns. The superior is the one of the home Betrieb."""

    home = Garage(client, db_session)
    boss = home.employee("Peter", "Keller")
    home.db.get(User, home.sandra).line_manager_user_id = boss
    home.db.add(DealershipMembership(user_id=home.sandra, dealership_id=garage.id))
    home.db.commit()
    home.add(0)
    path = f"people/{home.sandra}/patterns"
    assert garage.call("GET", path)["version"] == 0
    garage.call("POST", path, pattern(days=[FIVE[4]]), version=0, status=201)
    assert (len(home.call("GET", path)["current"]["days"]), len(garage.call("GET", path)["current"]["days"])) == (5, 1)
    address = f"/v1/dealerships/{garage.id}/worktime/{path}"
    assert client.get(address, headers=headers_of(garage.id, user_id=boss)).status_code == 403


def test_the_hours_of_somebody_who_left_stay_readable_and_get_no_new_ones(garage):
    garage.add(0, "2026-01-01")
    later = garage.add(1, "2027-02-01")["upcoming"][0]
    garage.db.get(User, garage.sandra).status = UserStatus.DEACTIVATED
    garage.db.commit()
    assert garage.call("GET", garage.path)["current"]["validFrom"] == "2026-01-01"
    reason = "worktime_person_not_in_dealership"
    garage.refused("POST", garage.path, pattern("2027-03-01"), 422, reason, version=2)
    garage.refused("PUT", f"{garage.path}/{later['id']}", pattern("2027-03-01"), 422, reason, version=2)
    assert garage.call("DELETE", f"{garage.path}/{later['id']}", version=2)["upcoming"] == []


# --- versions, repeats, two at once --------------------------------------------------------------------


def test_every_write_names_the_persons_version(garage):
    garage.call("POST", garage.path, pattern(), status=400)
    garage.call("POST", garage.path, pattern(), version=1, status=409)
    assert garage.db.scalar(select(func.count()).select_from(WorktimePerson)) == 0
    kept = garage.add(0)["current"]
    # A second pattern moves the version under whoever has the first one open.
    garage.call("POST", garage.path, pattern("2027-02-01"), version=0, status=409)
    garage.add(1, "2027-02-01")
    for method in ("PUT", "DELETE"):
        garage.call(method, f"{garage.path}/{kept['id']}", pattern(), status=400)
        garage.call(method, f"{garage.path}/{kept['id']}", pattern(), version=1, status=409)


def test_a_repeated_create_is_one(garage):
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = garage.call("POST", garage.path, pattern(), version=0, status=201, **key)
    assert garage.call("POST", garage.path, pattern(), version=0, status=201, **key) == first
    assert len(garage.facts()) == 1


@ROW_LOCKS
def test_two_first_writes_at_once_one_wins_and_the_other_is_stale(db_session, engine, garage):
    new_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    days = [DayHours(weekday=1, **HOURS)]

    def add(db, valid_from):
        entry = service.PatternEntry(valid_from=valid_from, stamps=True, two_weeks=False, template_id=None, days=days)
        service.add_pattern(
            db, dealership_id=garage.id, user_id=garage.sandra, expected_version=0, actor_id=None, entry=entry
        )

    def second():
        with new_session() as db:
            add(db, dt.date(2027, 2, 1))
            db.commit()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with new_session() as db:
            add(db, TODAY)
            waiting = pool.submit(second)
            with pytest.raises(TimeoutError):
                waiting.result(timeout=1)
            db.commit()
        with pytest.raises(ConflictError) as stale:
            waiting.result(timeout=20)
    assert stale.value.details == {"currentVersion": 1, "ifMatchVersion": 0}
    db_session.expire_all()
    assert db_session.scalars(select(WorktimePattern.valid_from)).all() == [TODAY]
