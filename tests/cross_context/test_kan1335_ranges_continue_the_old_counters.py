"""KAN-1335 (ADR-109, ADR-443): contracts and stock numbers draw from the
Betrieb's ranges in Platform and continue the sequence their modules numbered
with before; no number is issued twice, the old code numbering in turn
included (after a rollback, or a worker not yet deployed); the screen shows the true last number and a
frozen range; the nightly check reports a record whose number its range does
not know.
"""

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit_model import AuditEvent
from app.core.auth import create_access_token
from app.core.base import utcnow
from app.core.errors import UnprocessableEntityError
from app.core.permissions import ModuleCode
from app.core.reconciliation import RowsCheck
from app.inventory import reconciliation as inventory_reconciliation
from app.inventory.models.stock_item import StockItem, StockItemCondition, StockNumberSequence
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.inventory.services.stock_number import allocate_stock_number
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType, Location
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.models.number_range import NumberRange, NumberRangeDocumentType
from app.platform.organisation.services import number_range as ranges
from app.sales import reconciliation as sales_reconciliation
from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesNumberSequence
from app.sales.services.contract import create_contract
from app.sales.services.numbering import allocate_contract_number
from scripts import continue_contract_and_stock_number_ranges as script
from tests.dealership_support import valid_uid
from tests.postgres_only import ROW_LOCKS

CONTRACT = NumberRangeDocumentType.SALES_CONTRACT
STOCK = NumberRangeDocumentType.STOCK_NUMBER


@dataclass(frozen=True)
class _Kind:
    document_type: NumberRangeDocumentType
    prefix: str
    allocate: Callable[[Session, uuid.UUID], str]
    write: Callable[[Session, uuid.UUID], str]
    new_counter: Callable[[uuid.UUID, int], object]
    counter: Callable[[Session, uuid.UUID], object]


def _write_contract(db: Session, dealership_id: uuid.UUID) -> str:
    return create_contract(db, tenant_id=dealership_id, offer=None, actor_id=uuid.uuid4()).contract_number


def _write_stock_item(db: Session, dealership_id: uuid.UUID) -> str:
    data = StockItemCreate(vehicle_label="BMW 320d", condition=StockItemCondition.USED)
    return create_stock_item(db, tenant_id=dealership_id, data=data, actor_id=uuid.uuid4()).stock_number


KINDS = {
    "contract": _Kind(
        CONTRACT, "C", allocate_contract_number, _write_contract,
        lambda tenant, value: SalesNumberSequence(tenant_id=tenant, series="contract", next_value=value),
        lambda db, tenant: db.get(
            SalesNumberSequence, (tenant, "contract"), with_for_update=True, populate_existing=True
        ),
    ),
    "stock": _Kind(
        STOCK, "S", allocate_stock_number, _write_stock_item,
        lambda tenant, value: StockNumberSequence(tenant_id=tenant, next_value=value),
        lambda db, tenant: db.get(StockNumberSequence, tenant, with_for_update=True, populate_existing=True),
    ),
}


@pytest.fixture(params=KINDS, name="kind")
def _kind(request) -> _Kind:
    return KINDS[request.param]


def _old_code(kind: _Kind, db: Session, dealership_id: uuid.UUID) -> str:
    """What an instance deployed before KAN-1335 does: its own counter alone."""

    row = kind.counter(db, dealership_id)
    value = row.next_value  # type: ignore[attr-defined]
    row.next_value += 1  # type: ignore[attr-defined]
    db.flush()
    return f"{kind.prefix}-{value:06d}"


def _dealership(db: Session) -> Dealership:
    group = DealerGroup(name="Garage AG group")
    db.add(group)
    db.flush()
    dealership = Dealership(
        id=uuid.uuid4(), dealer_group_id=group.id, legal_name="Garage AG", franchise_type=FranchiseType.INDEPENDENT,
        address_street="Bahnhofstrasse", address_house_number="1", address_postal_code="8001",
        address_locality="Zürich", address_canton="ZH", phone="+41441234567", uid=valid_uid(),
    )
    db.add(dealership)
    db.flush()
    db.add(ModuleEntitlement(dealership_id=dealership.id, module=ModuleCode.SALES))
    ranges.seed_number_ranges(db, dealership_id=dealership.id, actor_id=None)
    db.commit()
    return dealership


def _range(db: Session, dealership_id: uuid.UUID, kind: _Kind) -> NumberRange:
    return db.scalars(
        select(NumberRange)
        .where(NumberRange.tenant_id == dealership_id, NumberRange.document_type == kind.document_type)
        .execution_options(populate_existing=True)
    ).one()


def _counted(db: Session, dealership_id: uuid.UUID, kind: _Kind, next_value: int) -> None:
    db.add(kind.new_counter(dealership_id, next_value))
    db.commit()


# --- the record draws from its range ----------------------------------------------------


def test_a_record_moves_and_freezes_its_range(db_session, kind):
    dealership = _dealership(db_session)

    assert kind.write(db_session, dealership.id) == f"{kind.prefix}-000001"
    assert kind.write(db_session, dealership.id) == f"{kind.prefix}-000002"

    row = _range(db_session, dealership.id, kind)
    assert (row.last_value, row.frozen_at is not None) == (2, True)


def test_the_range_continues_the_old_counter(db_session, kind):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)  # …-000001 to …-000003 exist

    assert kind.write(db_session, dealership.id) == f"{kind.prefix}-000004"
    assert kind.write(db_session, dealership.id) == f"{kind.prefix}-000005"

    row = _range(db_session, dealership.id, kind)
    assert (row.last_value, row.frozen_at is not None) == (5, True)
    [taken_over] = db_session.scalars(select(AuditEvent).where(AuditEvent.action == "number_range_continued")).all()
    assert (taken_over.entity_id, taken_over.before["lastValue"], taken_over.after["lastValue"]) == (row.id, None, 3)


def test_a_rolled_back_record_gives_its_number_back(db_session, kind):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)

    assert kind.allocate(db_session, dealership.id) == f"{kind.prefix}-000004"
    db_session.rollback()

    assert kind.allocate(db_session, dealership.id) == f"{kind.prefix}-000004"


# --- the old code numbers too (a rollback, a worker not yet deployed) ------------------


def test_old_and_new_code_in_turn_never_repeat_a_number(db_session, kind):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)

    numbers = []
    for allocate in (kind.allocate, None, None, kind.allocate, kind.allocate, None, kind.allocate):
        numbers.append(allocate(db_session, dealership.id) if allocate else _old_code(kind, db_session, dealership.id))
        db_session.commit()

    assert numbers == [f"{kind.prefix}-{n:06d}" for n in range(4, 11)]
    assert _range(db_session, dealership.id, kind).last_value == 10


@ROW_LOCKS
def test_old_and_new_code_at_once_are_gapless_and_never_duplicate(db_session, engine, kind):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    writers = 12
    start = threading.Barrier(writers)
    numbers: list[str] = []
    errors: list[BaseException] = []

    def write(old: bool) -> None:
        with factory() as session:
            try:
                start.wait()
                numbers.append(
                    _old_code(kind, session, dealership.id) if old else kind.allocate(session, dealership.id)
                )
                session.commit()
            except BaseException as exc:  # noqa: BLE001 — asserted empty below
                errors.append(exc)

    threads = [threading.Thread(target=write, args=(n % 3 == 0,)) for n in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert errors == []
    assert sorted(numbers) == [f"{kind.prefix}-{n:06d}" for n in range(4, 4 + writers)]


def test_a_yearly_range_restarts_and_the_old_counter_is_never_lowered(db_session, kind, monkeypatch):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)
    row = _range(db_session, dealership.id, kind)
    ranges.update_range(
        db_session, row=row, pattern="K-{year}-{counter:4}", start_value=None, yearly_reset=True, reason=None,
        actor_id=uuid.uuid4(), actor_is_platform_admin=False,
    )
    db_session.commit()

    monkeypatch.setattr(ranges, "swiss_year", lambda: 2026)
    assert kind.allocate(db_session, dealership.id) == "K-2026-0004"  # the Betrieb's own pattern stays
    assert kind.allocate(db_session, dealership.id) == "K-2026-0005"
    monkeypatch.setattr(ranges, "swiss_year", lambda: 2027)
    assert kind.allocate(db_session, dealership.id) == "K-2027-0001"
    assert kind.allocate(db_session, dealership.id) == "K-2027-0002"
    assert kind.counter(db_session, dealership.id).next_value == 6


# --- a range as the screen let it be edited or activation left it -----------------------


def test_a_range_activation_froze_untouched_is_taken_over_too(db_session, kind):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)
    row = _range(db_session, dealership.id, kind)
    row.frozen_at = frozen_at = utcnow()
    db_session.commit()

    assert kind.allocate(db_session, dealership.id) == f"{kind.prefix}-000004"
    db_session.commit()
    assert _range(db_session, dealership.id, kind).frozen_at == frozen_at


@pytest.mark.parametrize(
    ("pattern", "next_value", "number"),
    [("X-{counter:2}", 100, "000100"), ("X-{location_code}-{counter:5}", 4, "000004"), ("X-{location_code}-{counter:5}", 1, "000001")],
    ids=["too-few-digits", "location-code", "location-code-and-no-record-yet"],
)
def test_a_pattern_that_can_never_print_gives_way_to_the_seed(db_session, kind, pattern, next_value, number):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, next_value)
    row = _range(db_session, dealership.id, kind)
    row.pattern = pattern  # as the screen took it before KAN-1335
    db_session.commit()

    assert kind.allocate(db_session, dealership.id) == f"{kind.prefix}-{number}"
    row = _range(db_session, dealership.id, kind)
    assert row.pattern == ranges.SEEDS[kind.document_type].pattern
    audit = db_session.scalars(select(AuditEvent).where(AuditEvent.action == "number_range_continued")).one()
    assert (audit.before["pattern"], audit.after["pattern"]) == (pattern, row.pattern)


def test_the_location_code_is_refused_for_a_record_that_may_not_know_its_location(db_session, kind):
    dealership = _dealership(db_session)
    db_session.add(Location(tenant_id=dealership.id, name="Zürich", code="ZH1", location_types=[], is_active=True))
    db_session.commit()
    with pytest.raises(UnprocessableEntityError) as refused:
        ranges.validate(
            db_session, dealership_id=dealership.id, document_type=kind.document_type,
            pattern="{location_code}-{counter:5}", start_value=1, yearly_reset=False,
        )
    assert refused.value.details["reason"] == "number_pattern_location_unavailable"


# --- the script and the screen ----------------------------------------------------------


def test_the_script_shows_the_true_last_number_before_the_next_record(client, db_session, kind):
    """The ticket's defect: the screen said «Offen», next …-000001, while …-000003 existed."""

    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=dealership.dealer_group_id, roles=frozenset(),
        is_dealer_manager=True,
    )

    def shown() -> tuple[object, ...]:
        response = client.get(
            f"/v1/dealerships/{dealership.id}/number-ranges", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200, response.text
        [item] = [i for i in response.json()["items"] if i["documentType"] == kind.document_type.value]
        return item["lastValue"], item["nextNumber"], item["frozenAt"] is not None, item["inUse"]

    assert shown() == (None, f"{kind.prefix}-000001", False, True)
    change = (kind.document_type.value, dealership.id, 3)

    assert script.run(db_session, commit=False).continued == [change]
    assert shown() == (None, f"{kind.prefix}-000001", False, True)  # a dry run writes nothing

    assert script.run(db_session, commit=True).continued == [change]
    assert shown() == (3, f"{kind.prefix}-000004", True, True)

    again = script.run(db_session, commit=True)
    assert (again.continued, again.unchanged) == ([], 1)
    assert kind.write(db_session, dealership.id) == f"{kind.prefix}-000004"


def test_the_script_leaves_a_range_that_has_numbered_alone(db_session, kind):
    dealership = _dealership(db_session)
    kind.write(db_session, dealership.id)
    version = _range(db_session, dealership.id, kind).version

    report = script.run(db_session, commit=True)

    assert (report.continued, report.unchanged) == ([], 1)
    assert _range(db_session, dealership.id, kind).version == version


# --- the nightly check ------------------------------------------------------------------


def _unknown_numbers(db: Session, kind: _Kind) -> list[uuid.UUID]:
    module, model = (
        (sales_reconciliation, SalesContract) if kind.document_type is CONTRACT else (inventory_reconciliation, StockItem)
    )
    [check] = [c for c in module.CHECKS if isinstance(c, RowsCheck) and c.source_model is model]
    return list(check.find(db))


def _renumber(db: Session, kind: _Kind, dealership_id: uuid.UUID, number: str) -> uuid.UUID:
    """The Betrieb's newest record, given a number its range never handed out."""

    kind.write(db, dealership_id)
    if kind.document_type is CONTRACT:
        record = db.scalars(select(SalesContract).order_by(SalesContract.id.desc()).limit(1)).one()
        record.contract_number = number
    else:
        record = db.scalars(select(StockItem).order_by(StockItem.id.desc()).limit(1)).one()
        record.stock_number = number
    db.commit()
    return record.id


def test_a_record_its_range_numbered_is_no_finding(db_session, kind):
    dealership = _dealership(db_session)
    _counted(db_session, dealership.id, kind, 4)
    kind.write(db_session, dealership.id)
    assert _unknown_numbers(db_session, kind) == []


def test_a_record_of_an_untouched_range_is_a_finding(db_session, kind):
    """What stood on staging: records, and a range that had handed out nothing."""

    dealership = _dealership(db_session)
    record = _renumber(db_session, kind, dealership.id, f"{kind.prefix}-000003")
    row = _range(db_session, dealership.id, kind)
    row.last_value, row.frozen_at = None, None
    db_session.commit()
    assert _unknown_numbers(db_session, kind) == [record]


@pytest.mark.parametrize("number", ["{prefix}-000009", "ZZZ-1"], ids=["ahead-of-the-range", "no-pattern-of-the-range"])
def test_a_number_the_range_never_handed_out_is_a_finding(db_session, kind, number):
    dealership = _dealership(db_session)
    kind.write(db_session, dealership.id)
    record = _renumber(db_session, kind, dealership.id, number.format(prefix=kind.prefix))
    assert _unknown_numbers(db_session, kind) == [record]


def test_numbers_from_before_a_change_of_the_pattern_stay_known(db_session, kind, monkeypatch):
    """A platform admin changes the frozen range twice, the second time to one
    that starts again every year: the older records are not findings, one of a
    later counter this year is."""

    dealership = _dealership(db_session)
    monkeypatch.setattr(ranges, "swiss_year", lambda: 2026)
    for pattern, yearly in (("A{counter:3}", False), ("B-{year}-{counter:3}", True), ("B-{year}-{counter:3}", True)):
        kind.write(db_session, dealership.id)
        ranges.update_range(
            db_session, row=_range(db_session, dealership.id, kind), pattern=pattern, start_value=None,
            yearly_reset=yearly, reason="test", actor_id=uuid.uuid4(), actor_is_platform_admin=True,
        )
        db_session.commit()
    monkeypatch.setattr(ranges, "swiss_year", lambda: 2027)
    assert kind.write(db_session, dealership.id) == "B-2027-001"  # after …-000001, A002 and B-2026-003

    assert _unknown_numbers(db_session, kind) == []
    ahead = _renumber(db_session, kind, dealership.id, "B-2027-007")
    assert _unknown_numbers(db_session, kind) == [ahead]
