"""KAN-1805 — the nightly reconciliation reports two cars a Betrieb holds that carry one VIN,
whether on the item, on its vehicle-mdm record or only on its configuration (rule 10). Since
KAN-1558 every known way a VIN arrives refuses such a second car; this check names a pair that was
there before or came in another way. It reports and never repairs. Two trade-ins that contracts'
confirmations took in for one valuation are allowed (Anto, KAN-101) and left out.

The rows are written directly: the paths that would write them are exactly the ones KAN-1558 closed."""

import uuid

from app.core.base import utcnow
from app.core.reconciliation import ReconciliationAlarm
from app.inventory import reconciliation as inventory_reconciliation
from app.inventory.models.stock_item import StockItem
from app.inventory.services.stock_item import trade_in_ref
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.inventory.test_inventory_purchase_promotes import _token
from tests.inventory.test_kan1558_no_path_names_a_held_car_twice import (
    VIN,
    _configuration,
    _item_without_configuration,
    _tenant,
)

LABEL = "two held stock items carry one VIN (on the item, its vehicle_mdm record or its configuration)"
OTHER_VIN = "KNAFX411BH5126312"


def _findings(db_session) -> set[uuid.UUID]:
    db_session.expire_all()
    try:
        inventory_reconciliation.run(db_session)
    except ReconciliationAlarm as alarm:
        return {orphan.source_row_id for orphan in alarm.orphans if orphan.check_label == LABEL}
    return set()


def _with_configuration_vin(db_session, token: str, vin: str, *, ref: str | None = None) -> StockItem:
    """A pipeline car whose configuration alone carries `vin` (ADR-116: no record before the purchase)."""

    item = _item_without_configuration(db_session, token)
    item.configuration_id = uuid.UUID(_configuration(db_session, token, vin=vin))
    item.pipeline_ref = ref
    db_session.commit()
    return item


def test_a_car_whose_configuration_carries_another_held_cars_vin_is_reported_with_it(client, db_session):
    token = _token(client)
    on_the_item = _item_without_configuration(db_session, token, vin=VIN)
    on_the_configuration = _with_configuration_vin(db_session, token, VIN)
    _item_without_configuration(db_session, token, vin=OTHER_VIN)

    assert _findings(db_session) == {on_the_item.id, on_the_configuration.id}


def test_a_car_whose_record_carries_another_held_cars_vin_is_reported_with_it(client, db_session):
    token = _token(client)
    on_the_item = _item_without_configuration(db_session, token, vin=VIN)
    # A record's VIN with neither the item nor a configuration carrying it: a merged duplicate's (FR-V-12).
    on_the_record = _item_without_configuration(db_session, token, vin=OTHER_VIN)
    on_the_record.vehicle_id = create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None).id
    db_session.commit()

    assert _findings(db_session) == {on_the_item.id, on_the_record.id}


def test_a_configurations_own_spelling_names_the_same_car(client, db_session):
    token = _token(client)
    on_the_item = _item_without_configuration(db_session, token, vin=VIN)
    spelt = _with_configuration_vin(db_session, token, VIN.lower())

    assert _findings(db_session) == {on_the_item.id, spelt.id}


def test_two_trade_ins_of_one_valuation_on_two_contracts_are_allowed(client, db_session):
    token = _token(client)
    _with_configuration_vin(db_session, token, VIN, ref=trade_in_ref(uuid.uuid4()))
    _with_configuration_vin(db_session, token, VIN, ref=trade_in_ref(uuid.uuid4()))

    assert _findings(db_session) == set()


def test_a_trade_in_and_a_car_taken_in_otherwise_are_reported(client, db_session):
    token = _token(client)
    trade_in = _with_configuration_vin(db_session, token, VIN, ref=trade_in_ref(uuid.uuid4()))
    taken_in = _item_without_configuration(db_session, token, vin=VIN)

    assert _findings(db_session) == {trade_in.id, taken_in.id}


def test_a_car_out_of_stock_or_deleted_holds_nothing(client, db_session):
    token = _token(client)
    _item_without_configuration(db_session, token, vin=VIN)
    deleted = _with_configuration_vin(db_session, token, VIN)
    deleted.deleted_at = utcnow()
    left = _with_configuration_vin(db_session, token, VIN)
    left.left_stock_at = utcnow()
    db_session.commit()

    assert _findings(db_session) == set()


def test_another_betriebs_car_with_the_vin_is_no_pair(client, db_session):
    token, other_token = _token(client), _token(client)
    assert _tenant(token) != _tenant(other_token)
    _item_without_configuration(db_session, token, vin=VIN)
    _with_configuration_vin(db_session, other_token, VIN)

    assert _findings(db_session) == set()


def test_a_chassis_number_is_not_compared(client, db_session):
    # Unique only with its make (KAN-535): two makes may share one.
    token = _token(client)
    _with_configuration_vin(db_session, token, "123456")
    _with_configuration_vin(db_session, token, "123456")

    assert _findings(db_session) == set()


def test_the_check_reports_and_writes_nothing(client, db_session):
    token = _token(client)
    first = _item_without_configuration(db_session, token, vin=VIN)
    second = _with_configuration_vin(db_session, token, VIN)
    before = [(i.id, i.vin, i.configuration_id, i.version) for i in (first, second)]

    assert _findings(db_session) == {first.id, second.id}
    after = [
        (i.id, i.vin, i.configuration_id, i.version)
        for i in (db_session.get(StockItem, first.id), db_session.get(StockItem, second.id))
    ]
    assert after == before
