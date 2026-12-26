"""KAN-1378 (HO-04; slice H-6, H-7, H-9, H-10; ADR-408 (1)) — the registration («Einlösung») of a sold car.

A signed contract keeps a fixed list beside it: who registers the car, the points with who and when,
«Halter, falls abweichend» and a remark. Each point has a version of its own, so two people never
collide, and the contract's version never moves. «Papiere offen» is a column of the Sales list. Open
points hold nothing. Postgres lane (ADR-011)."""

import datetime as dt
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.contact.models.contact import Contact, ContactLifecycleStatus
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItem
from app.main import app
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.contract_registration import SalesContractRegistration
from app.sales.models.deal import SalesDeal
from tests.identity_support import create_user
from tests.platform.test_kan872_role_read_access import _betrieb
from tests.platform.test_kan872_role_read_access import _headers as role_headers
from tests.platform.test_user_deactivation import _as
from tests.sales.test_kan1376_contract_deposit import _call, _deal, _headers, _patch, _pending, _signed
from tests.sales.test_sales_contact_merged_consumer import _contact, _merge
from tests.sales.test_sales_idempotency import app_sessions_on_the_test_engine  # noqa: F401 - used by name
from tests.swiss_day_support import freeze_swiss_clock

pytestmark = pytest.mark.usefixtures("app_sessions_on_the_test_engine")

GARAGE = ["insurance", "papers_in", "plates", "new_registration_doc"]


def _path(contract_id, point: str | None = None) -> str:
    return f"/v1/sales/contracts/{contract_id}/registration" + (f"/points/{point}" if point else "")


def _get(client, contract_id, headers) -> dict:
    response = client.get(_path(contract_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _edit(client, contract_id, headers, if_match: int, **body):
    return client.patch(_path(contract_id), headers={**headers, "If-Match": str(if_match)}, json=body)


def _save(client, contract_id, headers, code: str, if_match: int, **body):
    return client.put(_path(contract_id, code), headers={**headers, "If-Match": str(if_match)}, json=body)


def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


def _refused(response, status: int) -> dict:
    assert response.status_code == status, response.text
    return response.json()["error"]["details"]


def _codes(registration: dict) -> list[str]:
    return [point["code"] for point in registration["points"]]


def _point(registration: dict, code: str) -> dict:
    return next(point for point in registration["points"] if point["code"] == code)


def _log(db_session, contract_id, action: str) -> list[AuditEvent]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_id == contract_id, AuditEvent.action == action)
            .order_by(AuditEvent.created_at, AuditEvent.id)
        )
    )


# --- the list ----------------------------------------------------------------------------------


def test_a_signed_contract_starts_with_the_garages_open_list(client, db_session):
    contract_id, headers = _signed(client, db_session)

    registration = _get(client, contract_id, headers)
    assert (registration["mode"], registration["version"], registration["vehicleKnown"]) == ("garage", 0, True)
    assert (registration["keeperContactId"], registration["keeperLabel"], registration["remark"]) == (None, None, None)
    assert _codes(registration) == GARAGE
    assert {(p["state"], p["version"], p["optional"], p["expired"]) for p in registration["points"]} == {
        ("open", 0, False, False)
    }
    assert registration["open"] is True
    # Reading writes nothing.
    assert db_session.scalar(select(func.count()).select_from(SalesContractRegistration)) == 0


def test_a_new_car_starts_with_the_inspection_report_any_other_with_the_annulled_document(client, db_session):
    contract_id, headers = _signed(client, db_session)
    papers = {}
    for condition in ("new", "used", "demo", "tagesz", None):
        db_session.execute(
            update(SalesContract)
            .where(SalesContract.id == contract_id)
            .values(vehicle_snapshot={"condition": condition} if condition else None)
        )
        db_session.commit()
        papers[condition] = _get(client, contract_id, headers)["paper"]
    assert papers == {
        "new": "inspection_report", "used": "cancelled_registration", "demo": "cancelled_registration",
        "tagesz": "cancelled_registration", None: None,
    }


def test_code_178_is_on_a_leasing_contracts_list_only(client, db_session):
    contract_id, headers = _pending(db_session)
    leasing = {"leasingDownPayment": "8000.00", "leasingTermMonths": 48, "leasingKmPerYear": 15000}
    assert _patch(client, contract_id, headers, **leasing).status_code == 200
    assert _call(client, "POST", "/confirm", contract_id, headers).status_code == 200
    assert _codes(_get(client, contract_id, headers)) == [
        "insurance", "papers_in", "plates", "code_178", "new_registration_doc",
    ]
    assert _point(_ok(_save(client, contract_id, headers, "code_178", 0, state="done")), "code_178")["state"] == "done"

    cash, other = _signed(client, db_session)
    refusal = _refused(_save(client, cash, other, "code_178", 0, state="done"), 409)
    assert (refusal["reason"], refusal["code"]) == ("registration_point_not_listed", "code_178")


def test_the_mfk_is_added_by_hand_with_its_day(client, db_session):
    contract_id, headers = _signed(client, db_session)
    assert "mfk" not in _codes(_get(client, contract_id, headers))

    added = _ok(_save(client, contract_id, headers, "mfk", 0, state="open"))
    assert _codes(added) == ["insurance", "papers_in", "plates", "mfk", "new_registration_doc"]
    assert (_point(added, "mfk")["state"], _point(added, "mfk")["version"]) == ("open", 1)
    done = _ok(_save(client, contract_id, headers, "mfk", 1, state="done", date="2027-02-01"))
    assert (_point(done, "mfk")["state"], _point(done, "mfk")["date"]) == ("done", "2027-02-01")

    # The buyer who registers himself brings the car to the MFK himself.
    _ok(_edit(client, contract_id, headers, 0, mode="buyer"))
    assert _refused(_save(client, contract_id, headers, "mfk", 2), 409)["reason"] == "registration_point_not_listed"


# --- a tick and its take-back --------------------------------------------------------------------


def test_a_tick_records_who_and_when_and_the_log_keeps_the_take_back(client, db_session, engine):
    betrieb = _betrieb(client, engine)
    seller = create_user(client, betrieb, firstName="Sara", lastName="Seller")
    contract_id, headers = _signed(client, db_session, betrieb, _as(seller))
    contract = client.get(f"/v1/sales/contracts/{contract_id}", headers=headers).json()
    events = db_session.scalar(select(func.count()).select_from(OutboxMessage))

    ticked = _point(
        _ok(_save(client, contract_id, headers, "insurance", 0, state="done", date="2026-12-20", insurer=" AXA ")),
        "insurance",
    )
    assert (ticked["state"], ticked["date"], ticked["insurer"], ticked["version"]) == ("done", "2026-12-20", "AXA", 1)
    assert ticked["closedByLabel"] == "Sara Seller" and ticked["closedAt"] is not None

    # The insurer corrected on a done point keeps who ticked it and when.
    corrected = _point(
        _ok(_save(client, contract_id, headers, "insurance", 1, state="done", date="2026-12-20", insurer="Zurich")),
        "insurance",
    )
    assert (corrected["insurer"], corrected["closedAt"], corrected["version"]) == ("Zurich", ticked["closedAt"], 2)

    taken_back = _point(_ok(_save(client, contract_id, headers, "insurance", 2, date="2026-12-20")), "insurance")
    assert (taken_back["state"], taken_back["closedAt"], taken_back["closedByLabel"]) == ("open", None, None)

    log = _log(db_session, contract_id, "registration_point_changed")
    assert [(e.before["state"], e.after["state"]) for e in log] == [("open", "done"), ("done", "done"), ("done", "open")]
    assert {e.actor_id for e in log} == {uuid.UUID(seller["id"])}
    assert log[0].after == {"code": "insurance", "state": "done", "date": "2026-12-20", "insurer": "AXA"}

    # The contract is what it was, to the version, and nobody else hears of it.
    assert client.get(f"/v1/sales/contracts/{contract_id}", headers=headers).json() == contract
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == events


def test_a_point_that_does_not_apply_is_closed_too(client, db_session):
    contract_id, headers = _signed(client, db_session)
    point = _point(_ok(_save(client, contract_id, headers, "insurance", 0, state="not_applicable")), "insurance")
    assert point["state"] == "not_applicable" and point["closedAt"] is not None


def test_the_same_point_sent_again_writes_nothing(client, db_session):
    contract_id, headers = _signed(client, db_session)
    _ok(_save(client, contract_id, headers, "papers_in", 0, state="done"))
    assert _point(_ok(_save(client, contract_id, headers, "papers_in", 1, state="done")), "papers_in")["version"] == 1
    # An open point nobody saved, sent open, stays unsaved.
    assert _point(_ok(_save(client, contract_id, headers, "plates", 0)), "plates")["version"] == 0
    assert len(_log(db_session, contract_id, "registration_point_changed")) == 1


def test_two_points_saved_at_once_never_collide_and_one_point_twice_does(client, db_session):
    """Two people read the page, then both tick. Each point is saved under its own version."""

    contract_id, headers = _signed(client, db_session)
    barrier = Barrier(2, timeout=10)

    def tick(code: str) -> int:
        with TestClient(app) as other:
            barrier.wait()
            return _save(other, contract_id, headers, code, 0, state="done").status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(tick, ["insurance", "papers_in"])) == [200, 200]
    states = {p["code"]: p["state"] for p in _get(client, contract_id, headers)["points"]}
    assert states == {"insurance": "done", "papers_in": "done", "plates": "open", "new_registration_doc": "open"}

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(tick, ["plates", "plates"])) == [200, 409]
    stale = _save(client, contract_id, headers, "plates", 0, state="done")
    assert _refused(stale, 409)["currentVersion"] == 1


def test_a_point_needs_if_match(client, db_session):
    contract_id, headers = _signed(client, db_session)
    assert client.put(_path(contract_id, "plates"), headers=headers, json={"state": "done"}).status_code == 400
    assert client.patch(_path(contract_id), headers=headers, json={"remark": "x"}).status_code == 400


# --- what belongs to which point -----------------------------------------------------------------


def test_the_plates_keep_their_kind_and_the_previous_cars_document(client, db_session):
    contract_id, headers = _signed(client, db_session)
    own = {"state": "open", "plateKind": "own", "previousDocumentReceived": True}
    saved = _point(_ok(_save(client, contract_id, headers, "plates", 0, **own)), "plates")
    assert (saved["plateKind"], saved["previousDocumentReceived"]) == ("own", True)
    # The previous car's document goes with the buyer's own plate only.
    new = _point(_ok(_save(client, contract_id, headers, "plates", 1, **{**own, "plateKind": "new"})), "plates")
    assert (new["plateKind"], new["previousDocumentReceived"]) == ("new", False)


@pytest.mark.parametrize(
    ("code", "body", "fields"),
    [
        ("papers_in", {"date": "2027-01-15"}, ["date"]),
        ("plates", {"insurer": "AXA"}, ["insurer"]),
        ("insurance", {"plateKind": "own", "previousDocumentReceived": True}, ["plateKind", "previousDocumentReceived"]),
    ],
)
def test_a_field_of_another_point_is_refused(client, db_session, code, body, fields):
    contract_id, headers = _signed(client, db_session)
    refusal = _refused(_save(client, contract_id, headers, code, 0, **body), 422)
    assert (refusal["reason"], refusal["fields"]) == ("registration_field_not_of_point", fields)


def test_registered_on_needs_its_day_and_never_a_future_one(client, db_session, monkeypatch):
    today = freeze_swiss_clock(monkeypatch)
    contract_id, headers = _signed(client, db_session)
    code = "new_registration_doc"

    assert _refused(_save(client, contract_id, headers, code, 0, state="done"), 422)["reason"] == "registration_day_missing"
    tomorrow = (today + dt.timedelta(days=1)).isoformat()
    refusal = _refused(_save(client, contract_id, headers, code, 0, state="done", date=tomorrow), 422)
    assert refusal["reason"] == "registration_day_future"

    done = _point(_ok(_save(client, contract_id, headers, code, 0, state="done", date=today.isoformat())), code)
    assert (done["state"], done["date"]) == ("done", today.isoformat())
    # Taken back, it has no day: the day says when the car was registered.
    back = _point(_ok(_save(client, contract_id, headers, code, 1, state="open", date=today.isoformat())), code)
    assert (back["state"], back["date"]) == ("open", None)


def test_an_insurance_proof_is_marked_expired_from_the_thirtieth_day(client, db_session, monkeypatch):
    today = freeze_swiss_clock(monkeypatch)
    contract_id, headers = _signed(client, db_session)

    def proof_of(days_ago: int, version: int, **body) -> dict:
        date = (today - dt.timedelta(days=days_ago)).isoformat()
        return _point(_ok(_save(client, contract_id, headers, "insurance", version, date=date, **body)), "insurance")

    assert proof_of(29, 0, state="done")["expired"] is False
    expired = proof_of(30, 1, state="done")
    assert (expired["expired"], expired["state"]) == (True, "done"), "a mark, not a change of state"
    assert proof_of(30, 2, state="not_applicable")["expired"] is False


# --- who registers -------------------------------------------------------------------------------


def test_a_change_of_who_registers_hides_the_ticks_and_keeps_them(client, db_session):
    contract_id, headers = _signed(client, db_session)
    _ok(_save(client, contract_id, headers, "insurance", 0, state="done", insurer="AXA"))
    _ok(_save(client, contract_id, headers, "plates", 0, state="done", plateKind="own"))

    buyer = _ok(_edit(client, contract_id, headers, 0, mode="buyer"))
    assert (buyer["mode"], buyer["version"]) == ("buyer", 1)
    assert [(p["code"], p["optional"]) for p in buyer["points"]] == [
        ("buyer_papers_given", False), ("plates", True),
    ]
    assert _refused(_save(client, contract_id, headers, "insurance", 1), 409)["reason"] == "registration_point_not_listed"

    none = _ok(_edit(client, contract_id, headers, 1, mode="none"))
    assert (none["points"], none["open"]) == ([], False)

    garage = _ok(_edit(client, contract_id, headers, 2, mode="garage"))
    assert _codes(garage) == GARAGE
    insurance = _point(garage, "insurance")
    assert (insurance["state"], insurance["insurer"], insurance["version"]) == ("done", "AXA", 1)
    assert _point(garage, "plates")["plateKind"] == "own"
    log = _log(db_session, contract_id, "registration_changed")
    assert [(e.before["mode"], e.after["mode"]) for e in log] == [
        ("garage", "buyer"), ("buyer", "none"), ("none", "garage"),
    ]


def test_the_buyers_paper_is_given_on_a_day(client, db_session, monkeypatch):
    today = freeze_swiss_clock(monkeypatch)
    contract_id, headers = _signed(client, db_session)
    assert _refused(_save(client, contract_id, headers, "buyer_papers_given", 0, state="done"), 409)
    _ok(_edit(client, contract_id, headers, 0, mode="buyer"))
    given = _ok(_save(client, contract_id, headers, "buyer_papers_given", 0, state="done", date=today.isoformat()))
    assert _point(given, "buyer_papers_given")["date"] == today.isoformat()
    assert given["open"] is False, "the buyer's plates may stay open"


def test_the_choice_cannot_be_cleared_and_the_same_again_writes_nothing(client, db_session):
    contract_id, headers = _signed(client, db_session)
    assert _edit(client, contract_id, headers, 0, mode=None).status_code == 422
    assert _ok(_edit(client, contract_id, headers, 0, mode="garage", remark="  "))["version"] == 0
    assert _ok(_edit(client, contract_id, headers, 0, remark="Schlüssel im Tresor"))["version"] == 1
    assert _refused(_edit(client, contract_id, headers, 0, remark="x"), 409)["currentVersion"] == 1
    saved = _ok(_edit(client, contract_id, headers, 1, mode="buyer"))
    assert (saved["mode"], saved["remark"]) == ("buyer", "Schlüssel im Tresor"), "only what is sent changes"
    assert _edit(client, contract_id, headers, 2, remark="x" * 501).status_code == 422


# --- the keeper ----------------------------------------------------------------------------------


def _group_of(db_session, contract_id) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    contract = db_session.get(SalesContract, contract_id)
    buyer = db_session.get(Contact, contract.contact_id)
    return contract.tenant_id, buyer.group_id, buyer.id


def test_the_keeper_is_a_contact_of_the_group_other_than_the_buyer(client, db_session):
    contract_id, headers = _signed(client, db_session)
    tenant_id, group_id, buyer_id = _group_of(db_session, contract_id)
    keeper = _contact(db_session, group_id, tenant_id, "Nora")

    named = _ok(_edit(client, contract_id, headers, 0, keeperContactId=str(keeper.id)))
    assert (named["keeperContactId"], named["keeperLabel"]) == (str(keeper.id), "Nora Keller")
    assert _log(db_session, contract_id, "registration_changed")[0].after == {
        "mode": "garage", "keeperContactId": str(keeper.id), "remark": None,
    }

    refusal = _refused(_edit(client, contract_id, headers, 1, keeperContactId=str(buyer_id)), 422)
    assert refusal["reason"] == "registration_keeper_is_buyer"
    foreign = _contact(db_session, uuid.uuid4(), uuid.uuid4(), "Fremd")
    assert _edit(client, contract_id, headers, 1, keeperContactId=str(foreign.id)).status_code == 404

    cleared = _ok(_edit(client, contract_id, headers, 1, keeperContactId=None))
    assert (cleared["keeperContactId"], cleared["keeperLabel"]) == (None, None)


def test_a_merged_contact_is_no_keeper_and_one_not_to_be_contacted_is(client, db_session):
    contract_id, headers = _signed(client, db_session)
    tenant_id, group_id, _ = _group_of(db_session, contract_id)
    duplicate = _contact(db_session, group_id, tenant_id, "Doppel")
    survivor = _contact(db_session, group_id, tenant_id, "Bleibt")
    _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id, group_id=group_id)
    refusal = _refused(_edit(client, contract_id, headers, 0, keeperContactId=str(duplicate.id)), 409)
    assert (refusal["reason"], refusal["mergedIntoContactId"]) == ("registration_keeper_merged", str(survivor.id))

    survivor.lifecycle_status = ContactLifecycleStatus.DO_NOT_CONTACT
    db_session.commit()
    assert _ok(_edit(client, contract_id, headers, 0, keeperContactId=str(survivor.id)))["keeperLabel"] == "Bleibt Keller"


# --- when it may be written -----------------------------------------------------------------------


def test_a_contract_that_is_not_signed_has_no_registration_to_write(client, db_session):
    contract_id, headers = _pending(db_session)
    assert _get(client, contract_id, headers)["open"] is False
    for refused in (
        _edit(client, contract_id, headers, 0, mode="none"),
        _save(client, contract_id, headers, "insurance", 0, state="done"),
    ):
        assert _refused(refused, 409)["reason"] == "contract_not_signed"


def test_an_invoiced_contracts_points_can_still_be_ticked(client, db_session):
    contract_id, headers = _signed(client, db_session)
    db_session.execute(
        update(SalesContract).where(SalesContract.id == contract_id).values(status=ContractStatus.INVOICED)
    )
    db_session.commit()
    assert _point(_ok(_save(client, contract_id, headers, "papers_in", 0, state="done")), "papers_in")["state"] == "done"


@pytest.mark.parametrize("known_item", [True, False])
def test_a_car_without_its_vehicle_record_takes_the_choice_but_no_point(client, db_session, known_item):
    """H-10: a factory order or a purchase not booked. The rest of the block and the handover work."""

    contract_id, headers = _signed(client, db_session)
    contract = db_session.get(SalesContract, contract_id)
    if known_item:
        db_session.execute(update(StockItem).where(StockItem.id == contract.stock_item_id).values(vehicle_id=None, vin=None))
    else:
        contract.stock_item_id = None
    db_session.commit()

    registration = _get(client, contract_id, headers)
    assert registration["vehicleKnown"] is False and _codes(registration) == GARAGE
    refusal = _refused(_save(client, contract_id, headers, "insurance", 0, state="done"), 409)
    assert refusal["reason"] == "registration_vehicle_unknown"
    assert _ok(_edit(client, contract_id, headers, 0, mode="buyer", remark="Werk"))["mode"] == "buyer"
    handover = client.put(
        f"/v1/sales/contracts/{contract_id}/handover", headers={**headers, "If-Match": "0"},
        json={"deliveryDate": "2027-03-01"},
    )
    assert handover.status_code == 200, handover.text


def test_another_betriebs_contract_does_not_exist(client, db_session):
    contract_id, _ = _signed(client, db_session)
    stranger = _headers(uuid.uuid4(), uuid.uuid4())
    assert client.get(_path(contract_id), headers=stranger).status_code == 404
    assert _edit(client, contract_id, stranger, 0, mode="none").status_code == 404
    assert _save(client, contract_id, stranger, "plates", 0, state="done").status_code == 404


def test_a_role_that_may_not_write_contracts_reads_the_list_and_ticks_nothing(client, db_session, engine):
    betrieb = _betrieb(client, engine)
    seller = create_user(client, betrieb)
    contract_id, _ = _signed(client, db_session, betrieb, _as(seller))
    reader = role_headers(engine, betrieb, AccessRole.FINANCE)
    assert client.get(_path(contract_id), headers=reader).status_code == 200
    assert _save(client, contract_id, reader, "plates", 0, state="done").status_code == 403
    assert _edit(client, contract_id, reader, 0, mode="none").status_code == 403


# --- «Papiere offen» on the Sales list -------------------------------------------------------------


def _papers_open(client, contract_id, headers) -> bool:
    return _deal(client, contract_id, headers)["papersOpen"]


def test_papers_open_follows_the_list_and_holds_nothing(client, db_session, monkeypatch):
    today = freeze_swiss_clock(monkeypatch).isoformat()
    contract_id, headers = _pending(db_session)
    assert _papers_open(client, contract_id, headers) is False
    assert _call(client, "POST", "/confirm", contract_id, headers).status_code == 200
    assert _papers_open(client, contract_id, headers) is True

    _ok(_save(client, contract_id, headers, "insurance", 0, state="done"))
    _ok(_save(client, contract_id, headers, "papers_in", 0, state="done"))
    _ok(_save(client, contract_id, headers, "plates", 0, state="not_applicable"))
    assert _papers_open(client, contract_id, headers) is True
    assert _ok(_save(client, contract_id, headers, "new_registration_doc", 0, state="done", date=today))["open"] is False
    assert _papers_open(client, contract_id, headers) is False

    # The list filters by it on the server, and a point added by hand opens it again.
    def listed(value: str) -> set[str]:
        page = client.get(f"/v1/sales/deals?filter=papersOpen:is:{value}&sort=papersOpen:asc", headers=headers)
        return {item["contractId"] for item in _ok(page)["items"]}

    assert (listed("true"), listed("false")) == (set(), {str(contract_id)})
    _ok(_save(client, contract_id, headers, "mfk", 0))
    assert (listed("true"), listed("false")) == ({str(contract_id)}, set())
    _ok(_save(client, contract_id, headers, "mfk", 1, state="done", date="2027-02-01"))
    _ok(_edit(client, contract_id, headers, 0, mode="buyer"))
    assert _papers_open(client, contract_id, headers) is True
    _ok(_edit(client, contract_id, headers, 1, mode="none"))
    assert _papers_open(client, contract_id, headers) is False


def test_a_cancelled_contracts_row_has_no_open_papers(client, db_session):
    contract_id, headers = _signed(client, db_session)
    assert _papers_open(client, contract_id, headers) is True
    cancelled = _call(client, "POST", "/cancel", contract_id, headers, json={"reason": "Kunde zurückgetreten"})
    assert cancelled.status_code == 200, cancelled.text
    db_session.expire_all()
    offer_id = db_session.get(SalesContract, contract_id).offer_id
    row = db_session.get(SalesDeal, offer_id)
    assert (row.entity_type, row.papers_open) == ("offer", False)
    # What was ticked stays on record beside the cancelled contract, which nobody writes any more.
    assert _refused(_save(client, contract_id, headers, "plates", 0, state="done"), 409)["reason"] == "contract_not_signed"
