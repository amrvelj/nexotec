"""KAN-1882: a closure's kind, part of the day and «every year» over the API: what a request may leave out,
which shapes are refused (by the API, and by the table itself), what the audit log says."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.audit_model import AuditEvent
from app.platform.organisation.models.location_schedule import ClosureDayPart, ClosureKind, LocationClosure
from tests.platform.test_dealership import _create_dealership
from tests.platform.test_kan204_locations import _create, _manager

FREE = {"kind": "extra_free_day", "startsOn": "2027-04-19", "endsOn": "2027-04-19", "reason": "Sechseläuten"}


class Closures:
    def __init__(self, client):
        self.client = client
        self.dealership = _create_dealership(client)["id"]
        self.location = _create(client, self.dealership)["id"]
        self.url = f"/v1/dealerships/{self.dealership}/locations/{self.location}/closures"

    def post(self, **body):
        return self.client.post(self.url, json=body, headers=_manager(self.dealership))

    def patch(self, closure, **body):
        headers = {**_manager(self.dealership), "If-Match": str(closure["version"])}
        return self.client.patch(f"{self.url}/{closure['id']}", json=body, headers=headers)


@pytest.fixture()
def closures(client):
    return Closures(client)


def _shape(body):
    return body["kind"], body["dayPart"], body["everyYear"]


def _refused_field(response):
    assert response.status_code == 422, response.text
    details = response.json()["error"]["details"]
    assert details["reason"] == "closure_shape_invalid"
    return details["field"]


def test_a_request_that_names_no_kind_enters_betriebsferien(closures):
    created = closures.post(startsOn="2027-07-19", endsOn="2027-07-23", reason="Sommer")
    assert created.status_code == 201, created.text
    assert _shape(created.json()) == ("company_holidays", "whole", False)


def test_a_half_and_a_yearly_free_day(closures, db_session):
    half = closures.post(**FREE, dayPart="afternoon")
    assert half.status_code == 201, half.text
    assert _shape(half.json()) == ("extra_free_day", "afternoon", False)
    yearly = closures.patch(half.json(), everyYear=True, dayPart="whole")
    assert yearly.status_code == 200, yearly.text
    listed = closures.client.get(closures.url, headers=_manager(closures.dealership)).json()["items"]
    assert [_shape(item) for item in (yearly.json(), *listed)] == [("extra_free_day", "whole", True)] * 2

    entity = uuid.UUID(half.json()["id"])
    log = {row.action: row for row in db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == entity))}
    assert {name: log["create"].after[name] for name in ("kind", "day_part", "every_year")} == {
        "kind": "extra_free_day", "day_part": "afternoon", "every_year": False,
    }
    assert (log["update"].before, log["update"].after) == (
        {"day_part": "afternoon", "every_year": False}, {"day_part": "whole", "every_year": True}
    )


def test_a_free_day_may_be_several_whole_days(closures):
    assert closures.post(**{**FREE, "endsOn": "2027-04-20"}).status_code == 201


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"kind": "company_holidays", "dayPart": "morning"}, "dayPart"),
        ({"kind": "company_holidays", "everyYear": True}, "everyYear"),
        ({"dayPart": "afternoon", "endsOn": "2027-04-20"}, "endsOn"),
        ({"everyYear": True, "endsOn": "2027-04-20"}, "endsOn"),
    ],
)
def test_a_shape_that_cannot_be_is_refused_on_entering_and_on_changing(closures, change, field):
    assert _refused_field(closures.post(**{**FREE, **change})) == field
    whole = closures.post(**FREE).json()
    assert _refused_field(closures.patch(whole, **change)) == field


def test_a_change_is_judged_with_what_stays(closures):
    half = closures.post(**FREE, dayPart="morning").json()
    assert _refused_field(closures.patch(half, endsOn="2027-04-20")) == "endsOn"
    assert _refused_field(closures.patch(half, kind="company_holidays")) == "dayPart"
    assert closures.patch(half, kind="company_holidays", dayPart="whole", endsOn="2027-04-20").status_code == 200


def test_the_three_fields_are_never_cleared_and_take_no_other_value(closures):
    whole = closures.post(**FREE).json()
    for change in ({"kind": None}, {"dayPart": None}, {"everyYear": None}, {"kind": "holiday"}, {"dayPart": "hours"}):
        assert closures.patch(whole, **change).status_code == 422, change


@pytest.mark.parametrize(
    ("constraint", "fields"),
    [
        ("company_holidays", {"kind": ClosureKind.COMPANY_HOLIDAYS, "day_part": ClosureDayPart.MORNING}),
        ("company_holidays", {"kind": ClosureKind.COMPANY_HOLIDAYS, "every_year": True}),
        ("single_day", {"day_part": ClosureDayPart.MORNING, "ends_on": dt.date(2027, 4, 20)}),
        ("single_day", {"every_year": True, "ends_on": dt.date(2027, 4, 20)}),
    ],
)
def test_the_table_refuses_the_same_shapes(closures, db_session, constraint, fields):
    day = dt.date(2027, 4, 19)
    row = {"starts_on": day, "ends_on": day, "kind": ClosureKind.EXTRA_FREE_DAY, **fields}
    db_session.add(LocationClosure(location_id=uuid.UUID(closures.location), reason="x", **row))
    with pytest.raises(IntegrityError, match=f"ck_location_closure_{constraint}"):
        db_session.flush()
    db_session.rollback()
