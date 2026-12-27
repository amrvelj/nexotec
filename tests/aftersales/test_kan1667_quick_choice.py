"""KAN-1667: the «Schnellwahl» of the service catalogue, and a package put onto an order as a job of
its own in one write.

- The list (criteria 1 to 6): its own version, at most 12 active packages of the Betrieb, each once;
  a package set inactive leaves it in the same write; reading it writes nothing.
- The write (criteria 7 to 9): the job and its positions together or not at all; every refusal is
  the one the two older writes give, and leaves no job behind; no column names the package.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select, update

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderJob, ServiceOrderPosition
from app.aftersales.models.service_quick_choice import ServiceQuickChoice, ServiceQuickChoiceEntry
from app.aftersales.services import package_quick_choice as quick_choice
from app.aftersales.services import service_packages as catalogue
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import Dealership
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    headers,
    make_betrieb,
    new_order,
    set_setting,
)
from tests.aftersales.test_kan818_service_catalogue import (
    _base,
    _category,
    _created,
    _labour,
    _manager,
    _package_body,
    _put,
    _put_back,
    _put_on_job,
    _reason,
    _seed_package,
    _session,
)
from tests.aftersales.test_kan964_article_position import PRICES_ENTERED, _article, _group, _ok, _parts
from tests.aftersales.test_kan964_package_articles import _deactivate
from tests.platform.test_configuration_copy import _copy, _entitle, _pair


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    made = make_betrieb(client, db_session)
    set_setting(db_session, made.id, PRICES_ENTERED, "net")
    return made


def _packages(client, betrieb: Betrieb, *names: str) -> list[dict]:
    return [_created(client, betrieb, _package_body(betrieb, name=name)) for name in names]


def _read_list(client, betrieb: Betrieb) -> dict:
    response = client.get(_base(betrieb), headers=headers(betrieb))
    assert response.status_code == 200, response.text
    return response.json()["quickChoice"]


def _put_list(client, betrieb: Betrieb, ids: list[str], version: int, request_headers: dict | None = None):
    return client.put(
        f"{_base(betrieb)}/quick-choice", json={"packageIds": ids},
        headers=request_headers or _manager(betrieb, if_match=version),
    )


def _chosen(client, betrieb: Betrieb, ids: list[str], version: int) -> dict:
    response = _put_list(client, betrieb, ids, version)
    assert response.status_code == 200, response.text
    return response.json()


def _add(client, betrieb: Betrieb, order: dict, package_id: str, **header_extra):
    return client.post(
        f"/v1/service-orders/{order['id']}/package-jobs", json={"servicePackageId": package_id},
        headers={**headers(betrieb, if_match=order["version"]), **header_extra},
    )


# --- the list (criteria 1 to 6) -----------------------------------------------------------------


def test_before_its_first_write_the_list_is_empty_at_version_1_and_reading_it_writes_nothing(
    client, db_session, betrieb
):
    _packages(client, betrieb, "Ölwechsel")

    assert _read_list(client, betrieb) == {"packageIds": [], "version": 1, "maximum": 12}
    assert db_session.scalar(select(func.count()).select_from(ServiceQuickChoice)) == 0


def test_the_list_keeps_its_order_and_moves_its_own_version_and_no_packages(client, db_session, betrieb):
    oil, wheels, brakes = _packages(client, betrieb, "Ölwechsel", "Räderwechsel", "Bremsen")

    first = _chosen(client, betrieb, [oil["id"], wheels["id"]], 1)
    assert first == {"packageIds": [oil["id"], wheels["id"]], "version": 2, "maximum": 12}
    second = _chosen(client, betrieb, [brakes["id"], wheels["id"], oil["id"]], 2)
    assert second["packageIds"] == [brakes["id"], wheels["id"], oil["id"]] and second["version"] == 3

    listed = client.get(_base(betrieb), headers=headers(betrieb)).json()
    assert listed["quickChoice"] == second
    assert {item["version"] for item in listed["items"]} == {1}
    places = db_session.execute(
        select(ServiceQuickChoiceEntry.place, ServiceQuickChoiceEntry.package_id).order_by(ServiceQuickChoiceEntry.place)
    ).all()
    assert [(place, str(package_id)) for place, package_id in places] == [
        (1, brakes["id"]), (2, wheels["id"]), (3, oil["id"]),
    ]


def test_a_change_is_audited_and_one_that_changes_nothing_writes_nothing(client, db_session, betrieb):
    oil, wheels = _packages(client, betrieb, "Ölwechsel", "Räderwechsel")
    _chosen(client, betrieb, [oil["id"]], 1)
    _chosen(client, betrieb, [oil["id"], wheels["id"]], 2)

    again = _chosen(client, betrieb, [oil["id"], wheels["id"]], 3)

    assert again["version"] == 3
    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "service_quick_choice").order_by(AuditEvent.created_at)
    ).all()
    assert [[p["name"] for p in event.after["packages"]] for event in events] == [
        ["Ölwechsel"], ["Ölwechsel", "Räderwechsel"],
    ]
    assert [p["name"] for p in events[1].before["packages"]] == ["Ölwechsel"]
    assert {event.tenant_id for event in events} == {betrieb.id}


def test_an_empty_list_written_first_writes_nothing(client, db_session, betrieb):
    assert _chosen(client, betrieb, [], 1)["version"] == 1
    assert db_session.scalar(select(func.count()).select_from(ServiceQuickChoice)) == 0


def test_a_write_on_an_old_list_is_refused_and_one_without_if_match_too(client, betrieb):
    oil, wheels = _packages(client, betrieb, "Ölwechsel", "Räderwechsel")
    _chosen(client, betrieb, [oil["id"]], 1)

    stale = _put_list(client, betrieb, [wheels["id"]], 1)
    missing = _put_list(client, betrieb, [wheels["id"]], 0, _manager(betrieb))

    assert stale.status_code == 409 and missing.status_code == 400
    assert _read_list(client, betrieb)["packageIds"] == [oil["id"]]


def test_the_refusals_of_a_list_name_their_reason(client, db_session, betrieb):
    many = _packages(client, betrieb, *[f"Paket {number:02d}" for number in range(1, 14)])
    other = make_betrieb(client, db_session)
    theirs = _created(client, other)
    inactive = _put(client, betrieb, many[0], _put_back(many[0], isActive=False)).json()

    def refused(ids: list[str]) -> dict:
        response = _put_list(client, betrieb, ids, 1)
        assert response.status_code == 422, response.text
        return response.json()["error"]["details"]

    assert refused([p["id"] for p in many]) == {"reason": "service_quick_choice_too_many", "maximum": 12}
    assert refused([many[1]["id"], many[1]["id"]])["reason"] == "service_quick_choice_named_twice"
    assert refused([theirs["id"]])["reason"] == "service_quick_choice_package_unknown"
    assert refused([str(uuid.uuid4())])["reason"] == "service_quick_choice_package_unknown"
    assert refused([inactive["id"]])["reason"] == "service_quick_choice_package_inactive"
    assert _read_list(client, betrieb) == {"packageIds": [], "version": 1, "maximum": 12}
    assert _chosen(client, betrieb, [p["id"] for p in many[1:]], 1)["version"] == 2


def test_the_manager_writes_the_desk_reads_and_the_module_and_the_betrieb_gate(client, db_session, betrieb):
    oil = _packages(client, betrieb, "Ölwechsel")[0]
    other = make_betrieb(client, db_session)
    path = f"{_base(betrieb)}/quick-choice"
    body = {"packageIds": [oil["id"]]}

    assert client.put(path, json=body, headers=headers(betrieb, if_match=1)).status_code == 403
    assert client.put(path, json=body, headers=_manager(other, if_match=1)).status_code == 404
    without = _manager(betrieb, if_match=1, entitlements=frozenset({ModuleCode.SALES.value}))
    assert client.put(path, json=body, headers=without).status_code == 404
    assert client.get(_base(betrieb), headers=headers(betrieb, AccessRole.TECHNICIAN)).status_code == 403
    assert _read_list(client, betrieb)["version"] == 1


def test_a_package_set_inactive_leaves_the_list_in_the_same_write_and_does_not_come_back(client, db_session, betrieb):
    oil, wheels, brakes = _packages(client, betrieb, "Ölwechsel", "Räderwechsel", "Bremsen")
    _chosen(client, betrieb, [oil["id"], wheels["id"], brakes["id"]], 1)

    # Together with another change of the package, as the dialog sends it.
    off = _put(client, betrieb, wheels, _put_back(wheels, name="Räderwechsel mit Einlagern", isActive=False))
    assert off.status_code == 200, off.text

    assert _read_list(client, betrieb) == {"packageIds": [oil["id"], brakes["id"]], "version": 3, "maximum": 12}
    places = db_session.scalars(select(ServiceQuickChoiceEntry.place).order_by(ServiceQuickChoiceEntry.place)).all()
    assert places == [1, 2]
    on = _put(client, betrieb, off.json(), _put_back(off.json(), isActive=True))
    assert on.status_code == 200, on.text
    assert _read_list(client, betrieb) == {"packageIds": [oil["id"], brakes["id"]], "version": 3, "maximum": 12}


def test_a_change_of_a_package_that_stays_active_leaves_the_list_alone(client, betrieb):
    oil = _packages(client, betrieb, "Ölwechsel")[0]
    _chosen(client, betrieb, [oil["id"]], 1)

    assert _put(client, betrieb, oil, _put_back(oil, name="Ölwechsel gross")).status_code == 200

    assert _read_list(client, betrieb) == {"packageIds": [oil["id"]], "version": 2, "maximum": 12}


def test_the_copy_from_a_sister_betrieb_carries_no_mark(client, engine):
    """The source's list stays the source's; the target keeps its own, also where its package is overwritten."""

    source, target, _, in_target, _ = _pair(client, engine)
    _entitle(engine, source, target, modules=(ModuleCode.AFTERSALES,))
    in_source, there = _category(engine, source, "Mechanik"), _category(engine, target, "Mechanik")
    for name in ("Ölwechsel", "Klimaservice"):
        _seed_package(engine, source, name, in_source)
    _seed_package(engine, target, "Klimaservice", there, time="2.00")

    def named(db, dealership: str) -> dict[str, uuid.UUID]:
        return {p.name: p.id for p in catalogue.list_packages(db, dealership_id=uuid.UUID(dealership))}

    with _session(engine) as db:
        for dealership, names in ((source, ("Ölwechsel", "Klimaservice")), (target, ("Klimaservice",))):
            quick_choice.replace_quick_choice(
                db, dealership_id=uuid.UUID(dealership), package_ids=[named(db, dealership)[name] for name in names],
                expected_version=1, actor_id=None,
            )

    copied = _copy(client, target, in_target, source, dry_run=False, subsets=("service_catalogue",))
    assert copied.status_code == 200, copied.text

    with _session(engine) as db:
        packages = named(db, target)
        assert set(packages) == {"Ölwechsel", "Klimaservice"}
        kept = quick_choice.read_quick_choice(db, dealership_id=uuid.UUID(target))
        assert (kept.package_ids, kept.version) == ([packages["Klimaservice"]], 2)


# --- the one write (criteria 7 to 9) --------------------------------------------------------------


def test_one_write_puts_the_package_onto_the_order_as_a_job_of_its_own(client, db_session, betrieb):
    package = _created(client, betrieb, _package_body(betrieb, name="Räderwechsel",
                                                      nameTranslations={"fr": "Changement de roues"}))
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), name="Service 30'000 km")

    response = _add(client, betrieb, order, package["id"])

    assert response.status_code == 201, response.text
    after = response.json()
    assert after["version"] == order["version"] + 1  # one write, one change of the order
    assert [job["name"] for job in after["jobs"]] == ["Service 30'000 km", "Räderwechsel"]
    job = after["jobs"][1]
    assert job["billingCategory"] == "customer" and job["answerState"] == "draft"
    labour, note = job["positions"]
    assert labour["kind"] == "labour_time" and labour["checkNeeded"] is True and labour["lineNet"] == "225.00"
    assert note["kind"] == "text" and [labour["sortIndex"], note["sortIndex"]] == [1, 2]
    history = db_session.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_type == "service_order", AuditEvent.entity_id == uuid.UUID(order["id"]))
        .order_by(AuditEvent.created_at, AuditEvent.id)
    ).all()
    assert [event.action for event in history][-3:] == [
        "service_order_job_added", "service_order_position_added", "service_order_position_added",
    ]
    assert {event.after["servicePackageName"] for event in history[-2:]} == {"Räderwechsel"}


def test_the_job_is_what_the_two_older_writes_make_of_the_package(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), name=package["name"])
    older = _put_on_job(client, betrieb, order, order["jobs"][0]["id"], package["id"]).json()

    both = _add(client, betrieb, older, package["id"]).json()

    def told(job: dict) -> dict:
        own = {"id", "sortIndex", "jobId", "createdAt", "updatedAt", "pricedAt"}
        return {
            **{key: value for key, value in job.items() if key not in {*own, "positions"}},
            "positions": [
                {key: value for key, value in position.items() if key not in own - {"sortIndex"}}
                for position in job["positions"]
            ],
        }

    assert told(both["jobs"][0]) == told(both["jobs"][1])


def test_nothing_on_the_order_names_the_package(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = new_order(client, db_session, betrieb)
    assert _add(client, betrieb, order, package["id"]).status_code == 201

    for model in (ServiceOrderJob, ServiceOrderPosition):
        assert not [column.name for column in model.__table__.columns if "package" in column.name]
        for row in db_session.execute(select(model.__table__)).mappings():
            assert uuid.UUID(package["id"]) not in row.values()


def test_the_same_key_sent_twice_adds_one_job(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = new_order(client, db_session, betrieb)
    key = {"Idempotency-Key": str(uuid.uuid4())}

    first = _add(client, betrieb, order, package["id"], **key)
    second = _add(client, betrieb, order, package["id"], **key)

    assert first.status_code == second.status_code == 201
    assert first.json()["version"] == second.json()["version"]
    assert db_session.scalar(select(func.count()).select_from(ServiceOrderJob)) == 1


def _no_job_left(db_session, order: dict) -> None:
    """Neither a job nor a position nor a new version: the write is all or nothing."""

    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(ServiceOrderJob)) == 0
    assert db_session.scalar(select(func.count()).select_from(ServiceOrderPosition)) == 0
    version = db_session.scalar(select(ServiceOrder.version).where(ServiceOrder.id == uuid.UUID(order["id"])))
    assert version == order["version"]


def _refused(client, db_session, betrieb: Betrieb, order: dict, package_id: str, reason: str) -> None:
    response = _add(client, betrieb, order, package_id)
    assert response.status_code == 409, response.text
    assert _reason(response) == reason
    _no_job_left(db_session, order)


def test_a_frozen_order_refuses_and_keeps_no_job(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = new_order(client, db_session, betrieb)
    cancelled = client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Abgesagt"},
                            headers=headers(betrieb, if_match=order["version"])).json()

    _refused(client, db_session, betrieb, cancelled, package["id"], "service_order_frozen")


def test_an_inactive_package_refuses_and_keeps_no_job(client, db_session, betrieb):
    package = _created(client, betrieb)
    assert _put(client, betrieb, package, _put_back(package, isActive=False)).status_code == 200

    _refused(client, db_session, betrieb, new_order(client, db_session, betrieb), package["id"],
             "service_package_inactive")


def test_a_betrieb_without_a_vat_rate_refuses_and_keeps_no_job(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = new_order(client, db_session, betrieb)
    db_session.execute(update(Dealership).where(Dealership.id == betrieb.id).values(vat_rate=None))
    db_session.commit()

    _refused(client, db_session, betrieb, order, package["id"], "service_order_vat_rate_not_set")


def test_a_category_without_a_rate_refuses_and_keeps_no_job(client, db_session):
    betrieb = make_betrieb(client, db_session, rate=None)
    package = _created(client, betrieb)

    _refused(client, db_session, betrieb, new_order(client, db_session, betrieb), package["id"],
             "service_package_labour_rate_missing")


@pytest.fixture()
def litre(client, betrieb) -> dict:
    return _ok(client.post(_parts(betrieb, "units"), json={"name": "l", "takesDecimals": True},
                           headers=_manager(betrieb)), 201)


def _with_article(client, betrieb: Betrieb, litre: dict, **prices) -> tuple[dict, dict]:
    """A package whose labour would land, and whose article each test below has refused."""

    group = _group(client, betrieb, "Verschleissteile")
    article = _article(client, betrieb, unit=litre["id"], group=group, number="OEL-5W30", name="Motorenöl", **prices)
    package = _created(client, betrieb, {"name": "Ölwechsel", "positions": [
        _labour(betrieb), {"kind": "article", "text": "", "articleId": article["id"], "quantity": "4.5"},
    ]})
    return package, article


def test_an_article_without_a_price_refuses_and_keeps_no_job(client, db_session, betrieb, litre):
    package, _ = _with_article(client, betrieb, litre)

    _refused(client, db_session, betrieb, new_order(client, db_session, betrieb), package["id"],
             "service_package_article_price_missing")


def test_an_inactive_article_refuses_and_keeps_no_job(client, db_session, betrieb, litre):
    package, article = _with_article(client, betrieb, litre, listPrice="24.00")
    _deactivate(client, betrieb, article)

    _refused(client, db_session, betrieb, new_order(client, db_session, betrieb), package["id"],
             "service_package_article_inactive")


def test_an_article_whose_unit_no_longer_takes_the_quantity_refuses_and_keeps_no_job(
    client, db_session, betrieb, litre
):
    package, _ = _with_article(client, betrieb, litre, listPrice="24.00")
    _ok(client.patch(_parts(betrieb, f"units/{litre['id']}"), json={"takesDecimals": False},
                     headers=_manager(betrieb, if_match=litre["version"])))

    _refused(client, db_session, betrieb, new_order(client, db_session, betrieb), package["id"],
             "service_package_article_quantity_unfit")


def test_who_may_not_change_the_order_puts_no_package_on_it(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = new_order(client, db_session, betrieb)
    path, body = f"/v1/service-orders/{order['id']}/package-jobs", {"servicePackageId": package["id"]}
    other = make_betrieb(client, db_session)

    technician = client.post(path, json=body, headers=headers(betrieb, AccessRole.TECHNICIAN, if_match=order["version"]))
    stranger = client.post(path, json=body, headers=headers(other, if_match=order["version"]))
    theirs = _add(client, betrieb, order, _created(client, other)["id"])
    stale = client.post(path, json=body, headers=headers(betrieb, if_match=order["version"] + 5))
    without = client.post(path, json=body, headers=headers(betrieb))

    assert [r.status_code for r in (technician, stranger, theirs, stale, without)] == [403, 404, 404, 409, 400]
    _no_job_left(db_session, order)


def test_the_two_older_writes_stay_as_they_were(client, db_session, betrieb):
    package = _created(client, betrieb)
    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    typed = _ok(add_position(client, betrieb, order, order["jobs"][0]["id"], kind="text", text="Von Hand"), 201)

    copied = _put_on_job(client, betrieb, typed, typed["jobs"][0]["id"], package["id"])

    assert copied.status_code == 201, copied.text
    after = copied.json()
    assert len(after["jobs"]) == 1 and after["version"] == typed["version"] + 1
    assert [p["sortIndex"] for p in after["jobs"][0]["positions"]] == [1, 2, 3]
