"""KAN-1389 (AS6-01): what a job needs — needs on a package and on a job, kinds of work, the hours to
plan (build slice 6, section 3.1; checks 601 to 605; ADR-517).

Checks 601 to 603 and 605's data end to end through the API; 604's «can be booked by hand» and its
read («Anforderungen unbekannt», `needsState: unknown`); the slice's paragraph «for every ticket»:
another Betrieb gets 404, a new POST honours an Idempotency-Key, a mutation takes If-Match; and the
copies of Planning's names (the nightly refresh, the copy from a sister Betrieb).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

from app.aftersales.models.work_needs import ServiceOrderJobQualification, ServiceWorkKind
from app.aftersales.services.package_labels import refresh_package_labels
from app.aftersales.services.service_catalogue_copier import ServiceCatalogueCopier
from app.core.audit_model import AuditEvent
from app.planning.models.lists import Qualification, TechnicianType, WorkplaceType
from tests import planning_support
from tests.aftersales.planner_support import make_planner
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.aftersales.test_kan812_order_in_planner import _book, at
from tests.aftersales.test_kan818_service_catalogue import (
    _base,
    _created,
    _manager,
    _package_body,
    _put,
    _put_on_job,
    _reason,
)


class Lists:
    def __init__(self, db, betrieb: Betrieb) -> None:
        def add(model, name: str):
            entry = model(tenant_id=betrieb.id, name=name)
            db.add(entry)
            db.flush()
            return str(entry.id)

        self.mechatroniker = add(TechnicianType, "Automobil-Mechatroniker")
        self.diagnostiker = add(TechnicianType, "Automobil-Diagnostiker")
        self.hochvolt = add(Qualification, "Hochvolt")
        self.klima = add(Qualification, "Klima")
        self.hebebuehne = add(WorkplaceType, "Hebebühne")
        self.diagnoseplatz = add(WorkplaceType, "Diagnoseplatz")
        db.commit()


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    made = make_betrieb(client, db_session)
    planning_support.set_setting(db_session, made.id, "planning.grid_minutes", 15)
    return made


@pytest.fixture()
def lists(db_session, betrieb) -> Lists:
    return Lists(db_session, betrieb)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _needs(technician=None, qualifications=(), workplace=None, none_needed=False) -> dict:
    return {"technicianTypeId": technician, "qualificationIds": list(qualifications), "workplaceTypeId": workplace,
            "noWorkplaceNeeded": none_needed}


def _job(order: dict, job_id: str) -> dict:
    return next(job for job in order["jobs"] if job["id"] == job_id)


def _planned(order: dict, job_id: str) -> dict:
    return next(job for job in order["planning"]["jobs"] if job["jobId"] == job_id)


def _named(needs: dict) -> tuple:
    return (
        needs["technicianType"]["name"] if needs["technicianType"] else None,
        [entry["name"] for entry in needs["qualifications"]],
        needs["workplaceType"]["name"] if needs["workplaceType"] else None,
        needs["noWorkplaceNeeded"],
    )


def _order_with_job(client, db_session, betrieb, name: str = "Service 30'000 km") -> tuple[dict, str]:
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), name)
    return order, order["jobs"][0]["id"]


def _set_needs(client, betrieb, order: dict, job_id: str, body: dict, **header_extra):
    return client.put(f"/v1/service-orders/{order['id']}/jobs/{job_id}/needs", json=body,
                      headers=headers(betrieb, if_match=order["version"], **header_extra))


def _pick(client, betrieb, order: dict, job_id: str, kind_id: str):
    return client.put(f"/v1/service-orders/{order['id']}/jobs/{job_id}/work-kind", json={"workKindId": kind_id},
                      headers=headers(betrieb, if_match=order["version"]))


def _hours(client, betrieb, order: dict, job_id: str, hours: str | None):
    return client.put(f"/v1/service-orders/{order['id']}/jobs/{job_id}/hours-to-plan", json={"hours": hours},
                      headers=headers(betrieb, if_match=order["version"]))


def _kinds(betrieb) -> str:
    return f"/v1/dealerships/{betrieb.id}/aftersales/work-kinds"


def _kind(client, betrieb, name: str, needs: dict, **header_extra) -> dict:
    return _ok(client.post(_kinds(betrieb), json={"name": name, "needs": needs},
                           headers={**_manager(betrieb), **header_extra}), 201)


def _package_with_needs(client, betrieb, lists: Lists, name: str = "Hochvolt-Service") -> dict:
    return _created(client, betrieb, _package_body(betrieb, name=name, needs=_needs(
        lists.mechatroniker, [lists.hochvolt], lists.hebebuehne)))


# --- check 601: from the package, a copy -----------------------------------------------------------


def test_601_a_job_takes_the_package_s_three_needs_and_a_later_change_of_the_package_changes_nothing(
    client, db_session, betrieb, lists
):
    package = _package_with_needs(client, betrieb, lists)
    assert _named(package["needs"]) == ("Automobil-Mechatroniker", ["Hochvolt"], "Hebebühne", False)
    order, job_id = _order_with_job(client, db_session, betrieb)
    assert _job(order, job_id)["needs"]["state"] == "unknown"

    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)
    needs = _job(order, job_id)["needs"]
    assert _named(needs) == ("Automobil-Mechatroniker", ["Hochvolt"], "Hebebühne", False)
    assert (needs["state"], needs["source"]) == ("named", "package")
    assert _planned(order, job_id)["needsState"] == "named"

    changed = _ok(_put(client, betrieb, package, {**_package_body(betrieb, name="Hochvolt-Service"),
                                                  "needs": _needs(lists.diagnostiker, [lists.klima])}))
    assert _named(changed["needs"]) == ("Automobil-Diagnostiker", ["Klima"], None, False)
    again = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _named(_job(again, job_id)["needs"]) == ("Automobil-Mechatroniker", ["Hochvolt"], "Hebebühne", False)


def test_a_package_put_without_needs_keeps_them_and_one_naming_none_gives_a_job_nothing_special(
    client, db_session, betrieb, lists
):
    package = _package_with_needs(client, betrieb, lists)
    renamed = _ok(_put(client, betrieb, package, _package_body(betrieb, name="HV-Service")))
    assert _named(renamed["needs"]) == ("Automobil-Mechatroniker", ["Hochvolt"], "Hebebühne", False)

    plain = _created(client, betrieb, _package_body(betrieb, name="Räderwechsel"))
    order = _ok(client.post(f"/v1/service-orders/{new_order(client, db_session, betrieb)['id']}/package-jobs",
                            json={"servicePackageId": plain["id"]},
                            headers=headers(betrieb, if_match=1)), 201)
    job = order["jobs"][0]
    # Ruling 401: a job from a package without needs is «keine besonderen Anforderungen», not unknown.
    assert (job["needs"]["state"], job["needs"]["source"]) == ("none", "package")


def test_a_second_package_adds_its_qualifications_and_keeps_the_job_s_type_and_workplace(
    client, db_session, betrieb, lists
):
    first = _package_with_needs(client, betrieb, lists)
    second = _created(client, betrieb, _package_body(betrieb, name="Klimaservice", needs=_needs(
        lists.diagnostiker, [lists.klima, lists.hochvolt], lists.diagnoseplatz)))
    order, job_id = _order_with_job(client, db_session, betrieb)
    order = _ok(_put_on_job(client, betrieb, order, job_id, first["id"]), 201)
    order = _ok(_put_on_job(client, betrieb, order, job_id, second["id"]), 201)

    assert _named(_job(order, job_id)["needs"]) == (
        "Automobil-Mechatroniker", ["Hochvolt", "Klima"], "Hebebühne", False,
    )


# --- check 602: changed on the job, the package unchanged ------------------------------------------


def test_602_the_advisor_removes_hochvolt_and_adds_klima_on_the_job_and_the_package_is_unchanged(
    client, db_session, betrieb, lists
):
    package = _package_with_needs(client, betrieb, lists)
    order, job_id = _order_with_job(client, db_session, betrieb)
    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)
    current = _job(order, job_id)["needs"]

    changed = _ok(_set_needs(client, betrieb, order, job_id, _needs(
        current["technicianType"]["id"], [lists.klima], current["workplaceType"]["id"])))
    needs = _job(changed, job_id)["needs"]
    assert _named(needs) == ("Automobil-Mechatroniker", ["Klima"], "Hebebühne", False)
    assert needs["source"] == "typed"
    assert changed["version"] == order["version"] + 1
    read = _ok(client.get(f"{_base(betrieb)}/{package['id']}", headers=headers(betrieb)))
    assert _named(read["needs"]) == ("Automobil-Mechatroniker", ["Hochvolt"], "Hebebühne", False)
    assert read["version"] == package["version"]

    history = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == uuid.UUID(order["id"]),
                                 AuditEvent.action == "service_order_job_changed")
        .order_by(AuditEvent.created_at.desc())
    ).first()
    assert history.before["qualificationIds"] == [lists.hochvolt]
    assert history.after["qualificationIds"] == [lists.klima]


def test_needs_on_the_job_are_refused_with_another_betrieb_s_entry_or_both_workplace_needs(
    client, db_session, betrieb, lists
):
    other = make_betrieb(client, db_session)
    foreign = Lists(db_session, other)
    order, job_id = _order_with_job(client, db_session, betrieb)

    refused = _set_needs(client, betrieb, order, job_id, _needs(qualifications=[foreign.hochvolt]))
    assert (refused.status_code, _reason(refused)) == (422, "planning_list_entry_unknown")
    both = _set_needs(client, betrieb, order, job_id, _needs(workplace=lists.hebebuehne, none_needed=True))
    assert both.status_code == 422
    stale = _set_needs(client, betrieb, {**order, "version": order["version"] - 1}, job_id, _needs())
    assert stale.status_code in (409, 412)
    assert db_session.scalar(select(func.count()).select_from(ServiceOrderJobQualification)) == 0


# --- check 603: a kind of work on a job typed by hand -----------------------------------------------


def test_603_a_job_typed_by_hand_is_unknown_until_the_advisor_picks_the_kind_of_work_diagnose(
    client, db_session, betrieb, lists
):
    diagnose = _kind(client, betrieb, "Diagnose", _needs(lists.diagnostiker, [lists.hochvolt], lists.diagnoseplatz))
    order, job_id = _order_with_job(client, db_session, betrieb, "Motorkontrollleuchte prüfen")
    assert _job(order, job_id)["needs"]["state"] == "unknown"
    assert _planned(order, job_id)["needsState"] == "unknown"

    picked = _ok(_pick(client, betrieb, order, job_id, diagnose["id"]))
    needs = _job(picked, job_id)["needs"]
    assert _named(needs) == ("Automobil-Diagnostiker", ["Hochvolt"], "Diagnoseplatz", False)
    assert (needs["state"], needs["source"], needs["workKind"]["name"]) == ("named", "work_kind", "Diagnose")
    assert _planned(picked, job_id)["needsState"] == "named"

    # A later change of the kind, or its deletion, changes no job.
    changed = _ok(client.put(f"{_kinds(betrieb)}/{diagnose['id']}", json={"name": "Diagnose", "needs": _needs()},
                             headers=_manager(betrieb, if_match=diagnose["version"])))
    assert changed["version"] == diagnose["version"] + 1
    gone = client.delete(f"{_kinds(betrieb)}/{diagnose['id']}", headers=_manager(betrieb, if_match=changed["version"]))
    assert gone.status_code == 204
    again = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _job(again, job_id)["needs"]["workKind"]["name"] == "Diagnose"
    assert _named(_job(again, job_id)["needs"]) == ("Automobil-Diagnostiker", ["Hochvolt"], "Diagnoseplatz", False)


def test_kinds_of_work_are_the_betrieb_s_own_unique_by_name_and_a_post_is_done_once_per_key(
    client, db_session, betrieb, lists
):
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = _kind(client, betrieb, "Achsvermessung", _needs(workplace=lists.hebebuehne), **key)
    replay = _kind(client, betrieb, "Achsvermessung", _needs(workplace=lists.hebebuehne), **key)
    assert replay["id"] == first["id"]
    assert db_session.scalar(select(func.count()).select_from(ServiceWorkKind)) == 1
    taken = client.post(_kinds(betrieb), json={"name": "achsvermessung"}, headers=_manager(betrieb))
    assert (taken.status_code, _reason(taken)) == (409, "planning_list_entry_name_taken")
    listed = _ok(client.get(_kinds(betrieb), headers=headers(betrieb)))
    assert [item["name"] for item in listed["items"]] == ["Achsvermessung"]
    # The desk reads them; only the manager writes.
    assert client.post(_kinds(betrieb), json={"name": "Karosserie"}, headers=headers(betrieb)).status_code == 403

    other = make_betrieb(client, db_session)
    assert client.get(_kinds(betrieb), headers=headers(other)).status_code == 404
    assert client.get(f"{_kinds(other)}/{first['id']}", headers=_manager(other)).status_code == 404
    assert client.put(f"{_kinds(other)}/{first['id']}", json={"name": "X"},
                      headers=_manager(other, if_match=1)).status_code == 404
    assert client.delete(f"{_kinds(other)}/{first['id']}", headers=_manager(other, if_match=1)).status_code == 404
    order, job_id = _order_with_job(client, db_session, other)
    assert _pick(client, other, order, job_id, first["id"]).status_code == 404


def test_another_betrieb_gets_not_found_on_a_job_s_needs_kind_and_hours(client, db_session, betrieb, lists):
    order, job_id = _order_with_job(client, db_session, betrieb)
    other = make_betrieb(client, db_session)
    kind = _kind(client, other, "Diagnose", _needs())

    assert _set_needs(client, other, order, job_id, _needs()).status_code == 404
    assert _pick(client, other, order, job_id, kind["id"]).status_code == 404
    assert _hours(client, other, order, job_id, "2.00").status_code == 404


# --- check 604: unknown needs can be booked by hand ------------------------------------------------


def test_604_a_job_with_unknown_needs_is_booked_by_hand(client, db_session, betrieb):
    planner = make_planner(client, db_session, betrieb)
    order, job_id = _order_with_job(client, db_session, betrieb, "Geräusch prüfen")
    assert _planned(order, job_id)["needsState"] == "unknown"

    booked = _ok(_book(client, betrieb, order, job_id, planner.lift_1, [planner.lea], at(1, 8), at(1, 9)), 201)
    planned = _planned(booked, job_id)
    assert planned["needsState"] == "unknown" and len(planned["bookings"]) == 1


# --- check 605: the hours to plan ----------------------------------------------------------------


def test_605_a_wish_without_hours_is_planned_with_one_step_of_the_grid_and_typed_hours_replace_it(
    client, db_session, betrieb
):
    order, job_id = _order_with_job(client, db_session, betrieb, "Geräusch prüfen")
    assert _planned(order, job_id)["hoursToPlan"] == {"hours": "0.2500", "source": "grid_step"}

    typed = _ok(_hours(client, betrieb, order, job_id, "2.00"))
    assert _planned(typed, job_id)["hoursToPlan"] == {"hours": "2.0000", "source": "typed"}
    assert typed["version"] == order["version"] + 1
    cleared = _ok(_hours(client, betrieb, typed, job_id, None))
    assert _planned(cleared, job_id)["hoursToPlan"]["source"] == "grid_step"
    assert _hours(client, betrieb, cleared, job_id, "0").status_code == 422


def test_the_hours_to_plan_are_the_labour_time_sold_until_hours_are_typed(client, db_session, betrieb):
    order, job_id = _order_with_job(client, db_session, betrieb)
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.50")), 201)
    assert _planned(order, job_id)["hoursToPlan"] == {"hours": "1.5000", "source": "sold"}
    typed = _ok(_hours(client, betrieb, order, job_id, "2.00"))
    assert _planned(typed, job_id)["hoursToPlan"] == {"hours": "2.0000", "source": "typed"}


def test_without_a_grid_and_nothing_sold_or_typed_the_hours_to_plan_are_not_known(client, db_session):
    plain = make_betrieb(client, db_session)
    order, job_id = _order_with_job(client, db_session, plain)
    assert _planned(order, job_id)["hoursToPlan"] == {"hours": None, "source": None}


# --- the copies of Planning's names -------------------------------------------------------------


def test_the_nightly_refresh_follows_a_renamed_entry_on_package_kind_and_job(client, db_session, betrieb, lists):
    package = _package_with_needs(client, betrieb, lists)
    kind = _kind(client, betrieb, "Diagnose", _needs(qualifications=[lists.hochvolt]))
    order, job_id = _order_with_job(client, db_session, betrieb)
    order = _ok(_put_on_job(client, betrieb, order, job_id, package["id"]), 201)
    db_session.execute(update(Qualification).where(Qualification.id == uuid.UUID(lists.hochvolt))
                       .values(name="Hochvolt (HV2)"))
    db_session.commit()

    refresh_package_labels(db_session)

    again = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _named(_job(again, job_id)["needs"])[1] == ["Hochvolt (HV2)"]
    read = _ok(client.get(f"{_base(betrieb)}/{package['id']}", headers=headers(betrieb)))
    assert _named(read["needs"])[1] == ["Hochvolt (HV2)"] and read["version"] == package["version"]
    listed = _ok(client.get(f"{_kinds(betrieb)}/{kind['id']}", headers=headers(betrieb)))
    assert _named(listed["needs"])[1] == ["Hochvolt (HV2)"] and listed["version"] == kind["version"]


def test_an_entry_deleted_in_planning_keeps_its_last_name_is_restamped_and_reported(client, db_session, betrieb, lists):
    """The run's confirming review, F1: Planning deletes a list entry no resource uses (it cannot see
    Aftersales' copies). The copy keeps its last name and is restamped, so the label-age gauge is not
    held up by a delete the Betrieb may make; reconciliation reports the orphan."""

    from sqlalchemy import delete

    from app.aftersales.models.service_package import ServicePackage
    from app.aftersales.services.need_labels import oldest_need_label_stamp

    package = _package_with_needs(client, betrieb, lists)
    db_session.execute(update(ServicePackage).values(technician_type_label_refreshed_at=func.now() - dt.timedelta(days=3)))
    db_session.commit()
    stale = oldest_need_label_stamp(db_session)
    db_session.execute(delete(TechnicianType).where(TechnicianType.id == uuid.UUID(lists.mechatroniker)))
    db_session.commit()

    report = refresh_package_labels(db_session)

    assert report.unresolved
    assert oldest_need_label_stamp(db_session) > stale
    row = db_session.scalar(select(ServicePackage).where(ServicePackage.id == uuid.UUID(package["id"])))
    assert row.technician_type_label == "Automobil-Mechatroniker"
    assert _need_findings(db_session) == [row.id]


def _need_findings(db) -> list[uuid.UUID]:
    from app.aftersales import reconciliation
    from app.core.reconciliation import find_rows_in_state

    return [hit for check in reconciliation._need_reference_checks() for hit, _ in find_rows_in_state(db, check)]


def test_a_need_naming_another_betrieb_s_entry_is_reported_though_the_refresh_restamps_it(
    client, db_session, betrieb, lists
):
    """The re-review of the run's F1 fix: the refresh restamps any id its Betrieb's lists do not return,
    so reconciliation must report a sister Betrieb's entry too, not only a deleted one."""

    from app.aftersales.models.service_package import ServicePackage

    sister = make_betrieb(client, db_session, sister_of=betrieb)
    theirs = Lists(db_session, sister)
    package = _package_with_needs(client, betrieb, lists)
    assert _need_findings(db_session) == []

    db_session.execute(update(ServicePackage).where(ServicePackage.id == uuid.UUID(package["id"]))
                       .values(workplace_type_id=uuid.UUID(theirs.hebebuehne)))
    db_session.commit()
    refresh_package_labels(db_session)

    assert _need_findings(db_session) == [uuid.UUID(package["id"])]


def test_the_copy_from_a_sister_finds_the_needs_by_name_or_skips_the_package(client, db_session, engine, betrieb, lists):
    sister = make_betrieb(client, db_session, sister_of=betrieb)
    db_session.add_all([
        TechnicianType(tenant_id=sister.id, name="automobil-mechatroniker"),
        Qualification(tenant_id=sister.id, name="Hochvolt"),
        WorkplaceType(tenant_id=sister.id, name="Hebebühne"),
    ])
    db_session.commit()
    _package_with_needs(client, betrieb, lists)
    _created(client, betrieb, _package_body(betrieb, name="Klimaservice", needs=_needs(qualifications=[lists.klima])))

    items = ServiceCatalogueCopier().copy(
        sessionmaker(bind=engine), source_dealership_id=betrieb.id, target_dealership_id=sister.id,
        actor_id=None, dry_run=False, arriving={},
    )

    assert {item.key: (item.outcome, item.reason) for item in items} == {
        "Hochvolt-Service": ("created", None), "Klimaservice": ("skipped", "planner_need_missing"),
    }
    copied = _ok(client.get(_base(sister), headers=headers(sister)))["items"][0]
    assert _named(copied["needs"]) == ("automobil-mechatroniker", ["Hochvolt"], "Hebebühne", False)
    assert copied["needs"]["qualifications"][0]["id"] != lists.hochvolt


def test_the_order_s_read_asks_the_needs_once_however_many_jobs_have_them(client, db_session, engine, betrieb, lists):
    from tests.aftersales.test_kan996_order_read_statements import _statements_of_read

    def order_of(jobs: int) -> dict:
        order = new_order(client, db_session, betrieb)
        for index in range(jobs):
            order = add_job(client, betrieb, order, f"Arbeit {index}")
            order = _ok(_set_needs(client, betrieb, order, order["jobs"][-1]["id"],
                                   _needs(qualifications=[lists.hochvolt, lists.klima])))
        return order

    few = _statements_of_read(client, engine, betrieb, order_of(1))
    many = _statements_of_read(client, engine, betrieb, order_of(4))

    assert len(many) == len(few), "\n".join(many)
    assert sum("FROM service_order_job_qualification" in statement for statement in many) == 1
    assert sum("FROM setting_value" in statement for statement in many) == 1  # O6, once: no job has hours
