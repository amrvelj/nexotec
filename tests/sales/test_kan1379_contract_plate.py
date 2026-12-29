"""KAN-1379 (HO-05; slice H-8; ADR-408 (2)) — the plate is typed at «Einlösung», on «Kontrollschilder».

One value on the contract, one editor. It is stated to the vehicles' register from the day «eingelöst
am» names, each correction with the plate it replaces; without that day the car carries it from the
invoice request. The log never holds a plate. Postgres lane (ADR-011).

`test_sales_invoice_plate_handover.py` covers «Rechnung anfordern»; `tests/vehicle/test_kan1379_sale_plate.py`
what the register does with a statement."""

import datetime as dt
import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select, update

from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import StateCheck, find_rows_in_state
from app.inventory.models.stock_item import StockItem
from app.platform.organisation.models.dealership import Dealership
from app.sales.models.contract import SalesContract
from app.sales.models.contract_registration import SalesContractRegistrationPoint
from app.sales.reconciliation import CHECKS
from app.vehicle.consumers import handle_contract_plate_recorded_message
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.sale_plate import VehicleSalePlate
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.sales.test_kan1376_contract_deposit import _headers, _pending, _signed
from tests.sales.test_kan1378_contract_registration import _edit, _get, _log, _ok, _point, _refused, _save
from tests.sales.test_sales_idempotency import app_sessions_on_the_test_engine  # noqa: F401 - used by name
from tests.sales.test_sales_invoice_plate_handover import _headers as _manager_headers
from tests.sales.test_sales_invoice_plate_handover import _invoiceable_contract, _post
from tests.swiss_day_support import freeze_swiss_clock
from tests.vin_support import unique_vin

pytestmark = pytest.mark.usefixtures("app_sessions_on_the_test_engine")

PLATES, REGISTERED = "plates", "new_registration_doc"
A_DAY = dt.timedelta(days=1)


@pytest.fixture()
def today(monkeypatch) -> dt.date:
    return freeze_swiss_clock(monkeypatch)


def _type(client, contract_id, headers, plate: str | None, **body):
    """«Kontrollschilder» saved with this plate, at the version it has now."""

    version = _point(_get(client, contract_id, headers), PLATES)["version"]
    canton, number = plate.split() if plate else (None, None)
    return _save(
        client, contract_id, headers, PLATES, version, **{"state": "open", "plate": number, "canton": canton, **body}
    )


def _register(client, contract_id, headers, day: dt.date | None, **body):
    """«Eingelöst am» this day; None takes the tick back."""

    version = _point(_get(client, contract_id, headers), REGISTERED)["version"]
    point = {"state": "done", "date": day.isoformat()} if day else {"state": "open"}
    return _save(client, contract_id, headers, REGISTERED, version, **point, **body)


def _facts(db_session, contract_id) -> list[dict]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.event_type == "sales.contract.plate_recorded", OutboxMessage.aggregate_id == contract_id)
        .order_by(OutboxMessage.occurred_at, OutboxMessage.id)
    )
    return [row.payload for row in rows]


def _stated(plate: str, day: dt.date) -> dict:
    return {"plate": plate, "canton": plate.split()[0], "validFrom": day.isoformat()}


def _said(fact: dict) -> dict:
    return {key: fact[key] for key in ("plate", "canton", "validFrom")}


NOTHING = {"plate": None, "canton": None, "validFrom": None}


# --- typed, kept, stated --------------------------------------------------------------------------


def test_the_plate_waits_until_the_car_is_registered(client, db_session, today):
    contract_id, headers = _signed(client, db_session)

    typed = _point(_ok(_type(client, contract_id, headers, "ZH 137901", plateKind="new")), PLATES)
    assert (typed["plate"], typed["canton"], typed["plateKind"], typed["state"]) == ("ZH 137901", "ZH", "new", "open")
    assert _get(client, contract_id, headers)["assignedPlate"] is None
    assert _facts(db_session, contract_id) == []

    registered = today - 2 * A_DAY
    read = _ok(_register(client, contract_id, headers, registered))
    assert read["assignedPlate"] == _stated("ZH 137901", registered)
    [fact] = _facts(db_session, contract_id)
    assert _said(fact) == _stated("ZH 137901", registered)
    assert (fact["revision"], fact["replaces"], fact["moveFrom"]) == (1, None, [])
    assert fact["invoiceRequestedAt"] is None
    contract = db_session.get(SalesContract, contract_id)
    assert (fact["contractId"], fact["contractNumber"]) == (str(contract_id), contract.contract_number)
    assert fact["stockItemId"] == str(contract.stock_item_id)
    assert fact["vehicleId"] == str(db_session.get(StockItem, contract.stock_item_id).vehicle_id)


def test_a_plate_typed_after_the_registration_is_stated_at_once(client, db_session, today):
    contract_id, headers = _signed(client, db_session)
    _ok(_register(client, contract_id, headers, today))
    assert _facts(db_session, contract_id) == []

    _ok(_type(client, contract_id, headers, "BE 77"))
    assert [_said(fact) for fact in _facts(db_session, contract_id)] == [_stated("BE 77", today)]


def test_a_correction_names_what_it_replaces(client, db_session, today):
    contract_id, headers = _signed(client, db_session)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))

    _ok(_type(client, contract_id, headers, "ZH 137910"))
    _ok(_register(client, contract_id, headers, today - A_DAY))

    facts = _facts(db_session, contract_id)
    assert [fact["revision"] for fact in facts] == [1, 2, 3]
    assert (_said(facts[1]), facts[1]["replaces"]) == (_stated("ZH 137910", today), _stated("ZH 137901", today))
    assert (_said(facts[2]), facts[2]["replaces"]) == (_stated("ZH 137910", today - A_DAY), _stated("ZH 137910", today))


def test_what_says_the_car_has_no_plate_takes_it_back(client, db_session, today):
    contract_id, headers = _signed(client, db_session)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))

    # The tick taken back: the plate stays typed and waits again.
    _ok(_register(client, contract_id, headers, None))
    assert _said(_facts(db_session, contract_id)[-1]) == NOTHING
    assert _facts(db_session, contract_id)[-1]["replaces"] == _stated("ZH 137901", today)
    assert _point(_get(client, contract_id, headers), PLATES)["plate"] == "ZH 137901"
    _ok(_register(client, contract_id, headers, today))
    assert _said(_facts(db_session, contract_id)[-1]) == _stated("ZH 137901", today)

    # «Ohne Einlösung» has no such point; back to the garage, it is there as it was.
    version = _get(client, contract_id, headers)["version"]
    assert _ok(_edit(client, contract_id, headers, version, mode="none"))["assignedPlate"] is None
    assert _said(_facts(db_session, contract_id)[-1]) == NOTHING
    back = _ok(_edit(client, contract_id, headers, version + 1, mode="garage"))
    assert back["assignedPlate"] == _stated("ZH 137901", today)

    # «Entfällt» and «kein Schild» clear it.
    dropped = _point(_ok(_type(client, contract_id, headers, "ZH 137901", state="not_applicable")), PLATES)
    assert (dropped["plate"], dropped["canton"]) == (None, None)
    assert _said(_facts(db_session, contract_id)[-1]) == NOTHING
    assert [fact["revision"] for fact in _facts(db_session, contract_id)] == list(range(1, 7))
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    assert _point(_ok(_type(client, contract_id, headers, "ZH 137901", plateKind="none")), PLATES)["plate"] is None


def test_a_caller_that_does_not_know_the_field_leaves_the_plate(client, db_session, today):
    contract_id, headers = _signed(client, db_session)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))

    kept = _point(_ok(_save(client, contract_id, headers, PLATES, 1, state="done", plateKind="own")), PLATES)
    assert (kept["plate"], kept["state"], kept["plateKind"]) == ("ZH 137901", "done", "own")
    assert len(_facts(db_session, contract_id)) == 1

    # Saving what is there already writes nothing; null clears it.
    same = _ok(_save(client, contract_id, headers, PLATES, 2, state="done", plateKind="own", plate="137 901", canton="zh"))
    assert _point(same, PLATES)["version"] == 2
    cleared = _ok(_save(client, contract_id, headers, PLATES, 2, state="open", plate=None, canton=None))
    assert (_point(cleared, PLATES)["plate"], cleared["assignedPlate"]) == (None, None)


# --- the register is asked ------------------------------------------------------------------------


def _another_car_with(db_session, contract_id, plate: str) -> VehiclePlate:
    contract = db_session.get(SalesContract, contract_id)
    car = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    db_session.commit()
    group = db_session.get(Dealership, contract.tenant_id).dealer_group_id
    return seed_plate(db_session, vehicle_id=car.id, group_id=group, plate=plate)


def _seller(db_session, client):
    """A signed contract and a seller whose token names the Betrieb's own group."""

    contract_id, _ = _signed(client, db_session)
    tenant = db_session.get(SalesContract, contract_id).tenant_id
    return contract_id, _headers(tenant, db_session.get(Dealership, tenant).dealer_group_id)


def test_a_plate_on_another_car_is_refused_and_the_answer_waits_with_it(client, db_session, today):
    contract_id, headers = _seller(db_session, client)
    other = _another_car_with(db_session, contract_id, "ZH 137901")
    answer = [{"plateId": str(other.id), "version": other.version}]

    refusal = _refused(_type(client, contract_id, headers, "ZH 137901"), 409)
    assert refusal["reason"] == "plate_current_on_other_vehicle"
    assert [holder["plateId"] for holder in refusal["holders"]] == [str(other.id)]
    assert _point(_get(client, contract_id, headers), PLATES)["plate"] is None

    _ok(_type(client, contract_id, headers, "ZH 137901", moveFrom=answer))
    assert _facts(db_session, contract_id) == []
    _ok(_register(client, contract_id, headers, today))
    [fact] = _facts(db_session, contract_id)
    assert fact["moveFrom"] == answer
    [logged] = _log(db_session, contract_id, "plate_recorded")
    assert logged.after["movedFromOtherVehicle"] is True


def test_the_other_car_is_asked_about_again_when_it_changed_meanwhile(client, db_session, today):
    contract_id, headers = _seller(db_session, client)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    other = _another_car_with(db_session, contract_id, "ZH 137901")

    refusal = _refused(_register(client, contract_id, headers, today), 409)
    assert refusal["reason"] == "plate_current_on_other_vehicle"
    assert _point(_get(client, contract_id, headers), REGISTERED)["state"] == "open"

    answer = [{"plateId": str(other.id), "version": other.version}]
    _ok(_register(client, contract_id, headers, today, moveFrom=answer))
    assert _facts(db_session, contract_id)[0]["moveFrom"] == answer


def test_an_answer_kept_with_the_plate_is_asked_again_when_the_other_car_s_entry_changed(
    client, db_session, today
):
    contract_id, headers = _seller(db_session, client)
    other = _another_car_with(db_session, contract_id, "ZH 137901")
    _ok(_type(client, contract_id, headers, "ZH 137901", moveFrom=[{"plateId": str(other.id), "version": other.version}]))
    other.version += 1
    db_session.commit()

    for refused in (_register(client, contract_id, headers, today), _register(client, contract_id, headers, today)):
        refusal = _refused(refused, 409)
        assert refusal["reason"] == "plate_current_on_other_vehicle"
        [holder] = refusal["holders"]
        assert (holder["plateId"], holder["version"]) == (str(other.id), other.version)

    answer = [{"plateId": str(other.id), "version": other.version}]
    _ok(_register(client, contract_id, headers, today, moveFrom=answer))
    assert _facts(db_session, contract_id)[0]["moveFrom"] == answer


def test_a_kept_answer_about_a_car_that_no_longer_has_the_plate_moves_nothing(client, db_session, today):
    contract_id, headers = _seller(db_session, client)
    other = _another_car_with(db_session, contract_id, "ZH 137901")
    _ok(_type(client, contract_id, headers, "ZH 137901", moveFrom=[{"plateId": str(other.id), "version": other.version}]))
    other.valid_to = today - A_DAY
    db_session.commit()

    _ok(_register(client, contract_id, headers, today))

    assert _facts(db_session, contract_id)[0]["moveFrom"] == []
    [logged] = _log(db_session, contract_id, "plate_recorded")
    assert logged.after["movedFromOtherVehicle"] is False


def test_another_day_of_the_same_plate_is_no_obstacle_to_itself(client, db_session, today):
    """The register has the contract's own entry; the statement replaces it."""

    contract_id, headers = _seller(db_session, client)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))
    message = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "sales.contract.plate_recorded")
    ).one()
    handle_contract_plate_recorded_message(db_session, message)
    db_session.commit()

    _ok(_register(client, contract_id, headers, today - A_DAY))
    assert _facts(db_session, contract_id)[-1]["moveFrom"] == []


@pytest.mark.parametrize(
    ("body", "reason"),
    [({"plate": "0123", "canton": "ZH"}, "plate_invalid"), ({"plate": "123", "canton": "XX"}, "plate_canton_invalid")],
)
def test_a_misspelt_plate_is_refused(client, db_session, body, reason):
    contract_id, headers = _signed(client, db_session)
    assert _refused(_save(client, contract_id, headers, PLATES, 0, state="open", **body), 422)["reason"] == reason


def test_the_plate_belongs_to_its_point_and_comes_with_its_canton(client, db_session):
    contract_id, headers = _signed(client, db_session)
    on_papers = _refused(_save(client, contract_id, headers, "papers_in", 0, plate="1", canton="ZH"), 422)
    assert (on_papers["reason"], on_papers["fields"]) == ("registration_field_not_of_point", ["plate"])
    move = [{"plateId": str(uuid.uuid4()), "version": 1}]
    assert _refused(_save(client, contract_id, headers, "papers_in", 0, moveFrom=move), 422)["fields"] == ["moveFrom"]
    for half in ({"plate": "123"}, {"canton": "ZH"}):
        assert _save(client, contract_id, headers, PLATES, 0, state="open", **half).status_code == 422


def test_a_cancelled_contract_still_says_what_was_done(client, db_session, today):
    """A cancellation takes nothing back: neither the registration nor the plate (FR-S-32)."""

    contract_id, headers = _signed(client, db_session)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))
    version = db_session.get(SalesContract, contract_id).version
    cancelled = client.post(
        f"/v1/sales/contracts/{contract_id}/cancel", json={"reason": "Kunde tritt zurück"},
        headers={**headers, "If-Match": str(version)},
    )
    assert cancelled.status_code == 200, cancelled.text

    read = _get(client, contract_id, headers)
    assert (_point(read, REGISTERED)["state"], _point(read, REGISTERED)["date"]) == ("done", today.isoformat())
    assert read["assignedPlate"] == _stated("ZH 137901", today)
    assert len(_facts(db_session, contract_id)) == 1


def test_a_pending_contract_takes_no_plate(client, db_session):
    contract_id, headers = _pending(db_session)
    refusal = _refused(_save(client, contract_id, headers, PLATES, 0, state="open", plate="1", canton="ZH"), 409)
    assert refusal["reason"] == "contract_not_signed"


# --- the log ---------------------------------------------------------------------------------------


def test_no_log_row_ever_holds_the_plate(client, db_session, today):
    contract_id, headers = _signed(client, db_session)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))
    _ok(_type(client, contract_id, headers, "ZH 137910"))
    _ok(_type(client, contract_id, headers, "ZH 137910", state="not_applicable"))

    rows = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == contract_id)).all()
    assert not [row.action for row in rows if "1379" in f"{row.before} {row.after}"]
    recorded = [
        {key: row.after[key] for key in ("corrected", "withdrawn", "movedFromOtherVehicle")}
        for row in _log(db_session, contract_id, "plate_recorded")
    ]
    assert recorded == [
        {"corrected": False, "withdrawn": False, "movedFromOtherVehicle": False},
        {"corrected": True, "withdrawn": False, "movedFromOtherVehicle": False},
        {"corrected": False, "withdrawn": True, "movedFromOtherVehicle": False},
    ]
    changes = _log(db_session, contract_id, "registration_point_changed")
    assert [(row.after.get("plateSet"), row.after.get("plateChanged")) for row in changes] == [
        (True, True), (None, None), (True, True), (False, True),
    ]


# --- «Rechnung anfordern» and the registration ----------------------------------------------------


def test_the_invoice_request_uses_the_plate_that_is_there(client, db_session, engine, today):
    dealership, contract, _ = _invoiceable_contract(db_session, engine)
    headers = _manager_headers(dealership)
    _ok(_type(client, contract.id, headers, "ZH 137901"))

    # One editor: another plate typed in the dialog is refused, the same one is no change.
    other = _refused(_post(client, dealership, contract, {"plate": "2", "canton": "ZH"}), 409)
    assert other["reason"] == "invoice_plate_already_set"
    assert _post(client, dealership, contract).status_code == 200
    [fact] = _facts(db_session, contract.id)
    assert (_said(fact), fact["revision"]) == (_stated("ZH 137901", today), 1)
    db_session.refresh(contract)
    assert fact["invoiceRequestedAt"] == contract.invoice_requested_at.isoformat()

    # The day it was registered is entered later: the plate gets that day.
    _ok(_register(client, contract.id, headers, today - A_DAY))
    last = _facts(db_session, contract.id)[-1]
    assert (_said(last), last["replaces"]) == (_stated("ZH 137901", today - A_DAY), _stated("ZH 137901", today))
    # And taken back again, it stays from the day the car has had it.
    _ok(_register(client, contract.id, headers, None))
    assert len(_facts(db_session, contract.id)) == 2


def test_a_registered_car_s_invoice_request_states_nothing_new(client, db_session, engine, today):
    dealership, contract, _ = _invoiceable_contract(db_session, engine)
    headers = _manager_headers(dealership)
    _ok(_type(client, contract.id, headers, "ZH 137901"))
    _ok(_register(client, contract.id, headers, today))

    assert _post(client, dealership, contract, {"plate": "137901", "canton": "ZH"}).status_code == 200
    assert len(_facts(db_session, contract.id)) == 1
    [audit] = _log(db_session, contract.id, "invoice_requested")
    assert audit.after["withPlate"] is True


def test_a_plate_typed_in_the_dialog_is_on_the_list_afterwards(client, db_session, engine, today):
    dealership, contract, _ = _invoiceable_contract(db_session, engine)
    headers = _manager_headers(dealership)
    _ok(_type(client, contract.id, headers, None, state="not_applicable"))

    assert _post(client, dealership, contract, {"plate": "137901", "canton": "ZH"}).status_code == 200
    read = _get(client, contract.id, headers)
    point = _point(read, PLATES)
    assert (point["plate"], point["state"], point["version"]) == ("ZH 137901", "open", 2)
    assert read["assignedPlate"] == _stated("ZH 137901", today)


def test_a_car_nobody_registers_takes_no_plate_in_the_dialog(client, db_session, engine, today):
    dealership, contract, _ = _invoiceable_contract(db_session, engine)
    _ok(_edit(client, contract.id, _manager_headers(dealership), 0, mode="none"))

    refusal = _refused(_post(client, dealership, contract, {"plate": "137901", "canton": "ZH"}), 409)
    assert refusal["reason"] == "registration_point_not_listed"
    assert _post(client, dealership, contract).status_code == 200


# --- what was there before, and rule 10 ------------------------------------------------------------


def _backfill(db_session) -> int:
    [path] = (Path(__file__).resolve().parents[2] / "alembic" / "versions" / "sales").glob("d4a9b7c1e832_*.py")
    spec = importlib.util.spec_from_file_location("kan1379_contract_plate", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    count = module.backfill(db_session.connection())
    db_session.commit()
    db_session.expire_all()
    return count


def _handed_over_before(db_session, contract_id, **payload) -> None:
    contract = db_session.get(SalesContract, contract_id)
    contract.invoice_requested_at = dt.datetime(2027, 1, 10, 9, tzinfo=dt.UTC)
    db_session.add(
        OutboxMessage(
            event_type="sales.contract.invoice_requested", event_version=1, occurred_at=dt.datetime.now(dt.UTC),
            correlation_id=uuid.uuid4(),
            tenant_id=contract.tenant_id, producer="sales", aggregate_type="sales_contract", aggregate_id=contract_id,
            payload={"contractId": str(contract_id), "deliveryDate": None, "requestedOn": "2027-01-10", **payload},
        )
    )
    db_session.commit()


def test_the_backfill_brings_back_the_plate_an_older_request_carried(client, db_session, today):
    dated, headers = _signed(client, db_session)
    _handed_over_before(db_session, dated, plate="ZH 137901", canton="ZH", deliveryDate="2027-01-20")
    undated, other = _signed(client, db_session)
    _ok(_save(client, undated, other, PLATES, 0, state="done", plateKind="own"))
    _handed_over_before(db_session, undated, plate="BE 77", canton="BE")
    without, third = _signed(client, db_session)
    _handed_over_before(db_session, without, plate=None, canton=None)
    dropped, fourth = _signed(client, db_session)
    _ok(_save(client, dropped, fourth, PLATES, 0, state="not_applicable"))
    _handed_over_before(db_session, dropped, plate="ZH 5", canton="ZH")
    unregistered, fifth = _signed(client, db_session)
    _ok(_edit(client, unregistered, fifth, 0, mode="none"))
    _handed_over_before(db_session, unregistered, plate="ZH 6", canton="ZH")

    assert _backfill(db_session) == 2
    assert _backfill(db_session) == 0

    assert _get(client, dated, headers)["assignedPlate"] == _stated("ZH 137901", dt.date(2027, 1, 20))
    kept = _point(_get(client, undated, other), PLATES)
    assert (kept["plate"], kept["state"], kept["plateKind"], kept["version"]) == ("BE 77", "done", "own", 1)
    assert _get(client, undated, other)["assignedPlate"] == _stated("BE 77", dt.date(2027, 1, 10))
    for contract_id, seller in ((without, third), (dropped, fourth), (unregistered, fifth)):
        assert _get(client, contract_id, seller)["assignedPlate"] is None

    # A correction names the plate the older request had recorded.
    _ok(_register(client, dated, headers, today))
    [fact] = _facts(db_session, dated)
    assert (fact["revision"], fact["replaces"]) == (1, _stated("ZH 137901", dt.date(2027, 1, 20)))
    assert fact["invoiceRequestedAt"] == db_session.get(SalesContract, dated).invoice_requested_at.isoformat()


def test_a_statement_the_register_never_took_is_reported(client, db_session, today):
    contract_id, headers = _signed(client, db_session)
    _ok(_type(client, contract_id, headers, "ZH 137901"))
    _ok(_register(client, contract_id, headers, today))
    label = "sales_contract_registration_point.sent_plate not applied by vehicle_sale_plate"
    [check] = [check for check in CHECKS if isinstance(check, StateCheck) and check.label == label]

    def reported() -> int:
        return len(find_rows_in_state(db_session, check))

    assert reported() == 0
    db_session.execute(
        update(SalesContractRegistrationPoint)
        .where(SalesContractRegistrationPoint.sent_plate_at.is_not(None))
        .values(sent_plate_at=dt.datetime.now(dt.UTC) - 2 * A_DAY)
    )
    db_session.commit()
    # A save of the point that says nothing new about the plate does not start the day again.
    _ok(_type(client, contract_id, headers, "ZH 137901", state="done"))
    assert reported() == 1

    message = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "sales.contract.plate_recorded")
    ).one()
    handle_contract_plate_recorded_message(db_session, message)
    db_session.commit()
    assert reported() == 0
    db_session.execute(delete(VehicleSalePlate))
    db_session.commit()
    assert reported() == 1
    assert db_session.scalar(select(func.count()).select_from(VehiclePlate)) == 1
