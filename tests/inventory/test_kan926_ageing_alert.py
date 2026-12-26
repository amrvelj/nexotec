"""KAN-926 (PRD-Stock FR-I-14; Anto, 2026-12-11; ADR-440): the nightly ageing alert.

A car in stock that has reached one of its Betrieb's thresholds (30/60/90 days unless it set its
own) states `inventory.stock_item.ageing_threshold_crossed` once per threshold; platform's consumer
tells the managers (`tests/platform/test_kan926_stock_ageing_notification.py`). Before,
`Dealership.ageing_alert_thresholds` was read by nothing and no alert ever fired.
"""

import datetime as dt
import importlib.util
import logging
import pathlib
import uuid
from zoneinfo import ZoneInfo

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.inventory.daily_jobs import run_daily_ageing_alerts
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services import ageing_alert
from app.inventory.services.ageing_alert import AGEING_THRESHOLD_CROSSED_EVENT, state_crossed_thresholds
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealershipStatus
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.public import get_ageing_alert_thresholds
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.migration_support import engine_for
from tests.postgres_only import POSTGRES_SQL
from tests.stock_support import create_in_stock_item, swiss_days_ago

_ZURICH = ZoneInfo("Europe/Zurich")

_VINS = (f"WVWZZZ1KZAW{n:06d}" for n in range(926_001, 926_999))


@pytest.fixture()
def engine(engine, request):
    """The migration test runs DDL, so it asks for `migrated_database` and gets a migrated copy of
    its own (KAN-1122); every other test keeps the shared schema."""

    with engine_for(request, engine) as chosen:
        yield chosen


@pytest.fixture()
def migrated_database():
    """Asked for by a test that runs DDL: it runs on a migrated copy (`engine`)."""


def _betrieb(db, *, thresholds: list[int] | None = None, sales: bool = True):
    dealership = _make_dealership(db)
    dealership.status = DealershipStatus.ACTIVE
    dealership.ageing_alert_thresholds = thresholds
    if sales:
        db.add(ModuleEntitlement(dealership_id=dealership.id, module=ModuleCode.SALES))
    db.commit()
    return dealership


def _car(db, tenant_id: uuid.UUID, *, days: int, checked: int | None = None, label: str = "VW Golf VIII") -> StockItem:
    """A car on the lot for `days` Swiss days, whose last check found `checked`."""

    item = create_in_stock_item(
        db, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label=label, condition=StockItemCondition.USED, vin=next(_VINS)),
    )
    _stand(db, item, days)
    item.ageing_checked_days = checked
    db.commit()
    return item


def _swiss_date(days_ago: int) -> dt.date:
    return swiss_days_ago(days_ago).astimezone(_ZURICH).date()


def _checked_days(db, item: StockItem) -> int | None:
    db.expire_all()
    return item.ageing_checked_days


def _stand(db, item: StockItem, days: int) -> None:
    item.in_stock_at = swiss_days_ago(days)
    db.commit()


def _facts(db, item: StockItem) -> list[OutboxMessage]:
    return list(
        db.scalars(
            select(OutboxMessage)
            .where(OutboxMessage.event_type == AGEING_THRESHOLD_CROSSED_EVENT, OutboxMessage.aggregate_id == item.id)
            .order_by(OutboxMessage.occurred_at)
        )
    )


def _thresholds_told(db, item: StockItem) -> list[int]:
    return [fact.payload["thresholdDays"] for fact in _facts(db, item)]


def test_a_car_states_each_threshold_once_as_it_reaches_it(db_session):
    betrieb = _betrieb(db_session)
    item = _car(db_session, betrieb.id, days=29, checked=28)

    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, item) == []

    told = []
    for days, expected in ((30, [30]), (31, [30]), (59, [30]), (60, [30, 60]), (90, [30, 60, 90]), (121, [30, 60, 90])):
        _stand(db_session, item, days)
        state_crossed_thresholds(db_session)
        state_crossed_thresholds(db_session)  # the same night again tells nothing twice
        told = _thresholds_told(db_session, item)
        assert told == expected, days
        assert _checked_days(db_session, item) == days

    fact = _facts(db_session, item)[0]
    assert fact.tenant_id == betrieb.id
    assert fact.payload == {
        "stockItemId": str(item.id),
        "stockNumber": item.stock_number,
        "vehicleLabel": "VW Golf VIII",
        "thresholdDays": 30,
        "daysInStock": 30,
    }


def test_the_days_are_the_standtage_counted_from_the_purchase_date(db_session):
    """KAN-1319: a car recorded today and bought 30 days ago has stood 30 days."""

    item = _car(db_session, _betrieb(db_session).id, days=0)
    item.purchase_date = _swiss_date(30)
    db_session.commit()

    state_crossed_thresholds(db_session)

    assert _thresholds_told(db_session, item) == [30]


def test_a_car_never_checked_states_the_highest_threshold_it_is_past_once(db_session):
    """A car booked with an old purchase date, or several nights without a worker: one notice."""

    item = _car(db_session, _betrieb(db_session).id, days=75)

    state_crossed_thresholds(db_session)

    assert _thresholds_told(db_session, item) == [60]
    assert _facts(db_session, item)[0].payload["daysInStock"] == 75


def test_the_betriebs_own_thresholds_win_over_the_default(db_session):
    betrieb = _betrieb(db_session, thresholds=[45, 14])
    item = _car(db_session, betrieb.id, days=30, checked=29)
    young = _car(db_session, betrieb.id, days=14, checked=13)
    sister = _car(db_session, _betrieb(db_session).id, days=45, checked=44)

    state_crossed_thresholds(db_session)

    assert _thresholds_told(db_session, item) == []  # 30 is the default's, not this Betrieb's
    assert _thresholds_told(db_session, young) == [14]
    assert _thresholds_told(db_session, sister) == []


def test_changed_thresholds_never_announce_days_already_behind_a_car(db_session):
    betrieb = _betrieb(db_session)
    item = _car(db_session, betrieb.id, days=50, checked=49)
    betrieb.ageing_alert_thresholds = [40, 55]
    db_session.commit()

    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, item) == []

    _stand(db_session, item, 55)
    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, item) == [55]


def test_a_car_not_on_the_lot_is_not_checked(db_session):
    betrieb = _betrieb(db_session)
    pipeline = create_stock_item(
        db_session, tenant_id=betrieb.id, actor_id=None,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.NEW),
    )
    sold = _car(db_session, betrieb.id, days=95, checked=29)
    sold.left_stock_at = utcnow()
    db_session.commit()

    result = state_crossed_thresholds(db_session)

    assert (result.checked, result.stated) == (0, 0)
    assert _facts(db_session, pipeline) == _facts(db_session, sold) == []


def test_a_purchase_booked_again_tells_nothing_twice_and_a_later_date_counts_anew(db_session):
    item = _car(db_session, _betrieb(db_session).id, days=65, checked=65)

    state_crossed_thresholds(db_session)  # stornoed and booked again under the same date
    assert _thresholds_told(db_session, item) == []

    _stand(db_session, item, 5)  # … under a later one
    state_crossed_thresholds(db_session)
    assert _checked_days(db_session, item) == 5
    _stand(db_session, item, 30)
    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, item) == [30]


@pytest.mark.parametrize(
    ("status", "sales"),
    [
        (DealershipStatus.PENDING_ONBOARDING, True),
        (DealershipStatus.SUSPENDED, True),
        (DealershipStatus.OFFBOARDED, True),
        (DealershipStatus.ACTIVE, False),
    ],
)
def test_a_betrieb_that_is_not_told_has_its_cars_stamped_all_the_same(db_session, status, sales):
    """Its activation must not announce its whole stock in one night."""

    betrieb = _betrieb(db_session, sales=sales)
    betrieb.status = status
    db_session.commit()
    item = _car(db_session, betrieb.id, days=75)

    state_crossed_thresholds(db_session)

    assert _facts(db_session, item) == []
    assert _checked_days(db_session, item) == 75


def test_the_stamp_is_no_change_of_the_car(db_session):
    item = _car(db_session, _betrieb(db_session).id, days=30, checked=29)
    version, updated_at = item.version, item.updated_at

    state_crossed_thresholds(db_session)

    db_session.expire_all()
    assert (item.version, item.updated_at, item.ageing_checked_days) == (version, updated_at, 30)


def test_every_batch_is_walked(db_session, monkeypatch):
    monkeypatch.setattr(ageing_alert, "_BATCH", 2)
    betrieb = _betrieb(db_session)
    cars = [_car(db_session, betrieb.id, days=30, checked=29) for _ in range(5)]

    result = state_crossed_thresholds(db_session)

    assert (result.checked, result.stated) == (5, 5)
    assert all(_thresholds_told(db_session, car) == [30] for car in cars)


@POSTGRES_SQL
def test_a_car_another_writer_holds_is_told_the_next_night(engine, db_session):
    betrieb = _betrieb(db_session)
    held = _car(db_session, betrieb.id, days=30, checked=29)
    free = _car(db_session, betrieb.id, days=30, checked=29)

    with sessionmaker(bind=engine)() as holder:
        holder.execute(text("SELECT id FROM stock_item WHERE id = :id FOR NO KEY UPDATE"), {"id": held.id})
        with sessionmaker(bind=engine)() as job_db:
            job_db.execute(text("SET lock_timeout = '3s'"))  # a job that waited would fail here, not hang
            state_crossed_thresholds(job_db)
        holder.rollback()

    assert _thresholds_told(db_session, free) == [30]
    assert _thresholds_told(db_session, held) == []

    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, held) == [30]


def test_the_job_logs_its_counts(db_session, caplog):
    betrieb = _betrieb(db_session)
    _car(db_session, betrieb.id, days=30, checked=29)
    _car(db_session, betrieb.id, days=3, checked=2)

    with caplog.at_level(logging.INFO, logger="app.inventory.daily_jobs"):
        run_daily_ageing_alerts(db_session)

    assert "inventory.ageing_alerts: checked=2 stated=1 reserved=0" in caplog.messages


# --- platform's answer -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("own", "expected"),
    [(None, (30, 60, 90)), ([90, 45, 45], (45, 90)), ([0, -5, 20], (20,)), ([], ())],
)
def test_the_thresholds_are_the_betriebs_own_ascending_or_the_default(db_session, own, expected):
    betrieb = _betrieb(db_session, thresholds=own)
    assert get_ageing_alert_thresholds(db_session, {betrieb.id, uuid.uuid4()}) == {betrieb.id: expected}


def test_a_sales_module_that_has_ended_answers_nothing(db_session):
    betrieb = _betrieb(db_session, sales=False)
    db_session.add(
        ModuleEntitlement(
            dealership_id=betrieb.id, module=ModuleCode.SALES, valid_to=utcnow() - dt.timedelta(days=1),
            valid_from=utcnow() - dt.timedelta(days=9),
        )
    )
    db_session.commit()
    assert get_ageing_alert_thresholds(db_session, {betrieb.id}) == {}


# --- the migration ---------------------------------------------------------------------------

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "inventory"


def _migration():
    (path,) = _VERSIONS.glob("4c7f1e92ab38_*.py")
    spec = importlib.util.spec_from_file_location("kan926_ageing_checked_days", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@POSTGRES_SQL
def test_the_cars_in_stock_at_the_upgrade_are_stamped_not_announced(engine, migrated_database, db_session):
    betrieb = _betrieb(db_session)
    old = _car(db_session, betrieb.id, days=95)
    bought_earlier = _car(db_session, betrieb.id, days=2)
    bought_earlier.purchase_date = _swiss_date(61)
    sold = _car(db_session, betrieb.id, days=95)
    sold.left_stock_at = utcnow()
    pipeline = create_stock_item(
        db_session, tenant_id=betrieb.id, actor_id=None,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.NEW),
    )
    db_session.commit()
    ids = [old.id, bought_earlier.id, sold.id, pipeline.id]
    db_session.close()

    migration = _migration()
    for step in (migration.downgrade, migration.upgrade):
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()

    cars = [db_session.get(StockItem, item_id) for item_id in ids]
    assert [car.ageing_checked_days for car in cars] == [95, 61, None, None]
    assert state_crossed_thresholds(db_session).stated == 0
