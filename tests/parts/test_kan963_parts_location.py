"""KAN-963 (ADR-267 (2)): Parts' own row for a location of the Betrieb — made with the first
thing an article keeps there, its copy of the location's name refreshed nightly
(`parts.location_labels`) with the label age on the heartbeat (`parts.location`), reported by
reconciliation when the location is gone, and exported with the Betrieb's data."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, update

from app.core.base import utcnow
from app.core.reconciliation import ReconciliationAlarm
from app.parts import daily_jobs, reconciliation
from app.parts.models.article_location import ArticleLocation, ArticlePrice, PartsLocation
from app.parts.services import locations
from app.parts.services.data_export import PartsExporter
from app.platform.organisation.models.dealership import Location
from tests import parts_support as p
from tests.parts import article_support as a


@pytest.fixture()
def shop(client, db_session) -> a.Shop:
    shop = a.make_shop(client, db_session, p.betrieb(client, db_session, modules=p.WITH_PARTS))
    a.setting(db_session, shop, "parts.prices_entered", "gross")
    return shop


def _rows(db_session) -> dict[str, tuple[str, dt.datetime]]:
    db_session.expire_all()
    return {
        str(row.location_id): (row.location_label, row.location_label_refreshed_at)
        for row in db_session.scalars(select(PartsLocation))
    }


def test_the_first_thing_kept_at_a_location_makes_its_row_once(client, db_session, shop):
    seat = a.seat(db_session, shop)
    assert _rows(db_session) == {}

    article = a.create(client, shop, prices=[{"locationId": seat, "purchasePrice": "4.90"}])
    a.create_stock(client, shop, "FI-OEL-2241", "Ölfilter", locations=[{"locationId": seat, "storagePlace": "R1"}])
    a.change(client, shop, article, {"prices": [{"locationId": seat, "purchasePrice": "5.10"}]})

    assert list(_rows(db_session)) == [seat]
    assert _rows(db_session)[seat][0] == a.seat_name(db_session, shop)


def test_the_nightly_job_takes_the_locations_new_name(client, db_session, shop):
    seat = a.seat(db_session, shop)
    north = a.location(db_session, shop, "Filiale Nord")
    a.create(
        client,
        shop,
        prices=[{"locationId": seat, "purchasePrice": "4.90"}, {"locationId": north, "purchasePrice": "4.90"}],
    )
    long_ago = utcnow() - dt.timedelta(days=3)
    db_session.execute(update(PartsLocation).values(location_label_refreshed_at=long_ago))
    db_session.execute(update(Location).where(Location.id == uuid.UUID(north)).values(name="Filiale Nord-Ost"))
    db_session.commit()
    assert locations.oldest_location_label_age_seconds(db_session) > 2 * 86400

    daily_jobs.run_daily_location_labels(db_session)

    rows = _rows(db_session)
    assert (rows[north][0], rows[seat][0]) == ("Filiale Nord-Ost", a.seat_name(db_session, shop))
    assert locations.oldest_location_label_age_seconds(db_session) < 3600


def test_the_nightly_job_leaves_a_row_whose_location_is_gone_or_another_betriebs(client, db_session, shop):
    seat = a.seat(db_session, shop)
    north = a.location(db_session, shop, "Filiale Nord")
    a.create(
        client,
        shop,
        prices=[{"locationId": seat, "purchasePrice": "4.90"}, {"locationId": north, "purchasePrice": "4.90"}],
    )
    foreign = a.seat_of(db_session, p.betrieb(client, db_session))
    long_ago = utcnow() - dt.timedelta(days=3)
    db_session.execute(update(PartsLocation).values(location_label_refreshed_at=long_ago))
    db_session.execute(
        update(PartsLocation).where(PartsLocation.location_id == uuid.UUID(seat)).values(location_id=uuid.uuid4())
    )
    db_session.execute(
        update(PartsLocation).where(PartsLocation.location_id == uuid.UUID(north)).values(location_id=foreign)
    )
    db_session.commit()

    report = locations.refresh_location_labels(db_session)

    assert (len(report.unresolved), report.changed, report.restamped) == (2, [], 0)
    assert sorted(label for label, _stamp in _rows(db_session).values()) == sorted(
        ["Filiale Nord", a.seat_name(db_session, shop)]
    )
    assert locations.oldest_location_label_age_seconds(db_session) > 2 * 86400  # the alarm shows it


def test_no_row_no_label_age(db_session):
    assert locations.oldest_location_label_age_seconds(db_session) is None


def test_the_heartbeat_records_the_age_of_the_stalest_location_label(client, db_session, shop, monkeypatch):
    from app import worker

    a.create(client, shop, prices=[{"locationId": a.seat(db_session, shop), "purchasePrice": "4.90"}])
    db_session.execute(update(PartsLocation).values(location_label_refreshed_at=utcnow() - dt.timedelta(days=3)))
    db_session.commit()
    recorded: dict[str, float | None] = {}
    monkeypatch.setattr(worker, "record_label_age_seconds", lambda label, age: recorded.__setitem__(label, age))

    worker._heartbeat(db_session, worker.InProcessTransport(lambda: db_session))

    assert recorded["parts.location"] > 2 * 86400


@pytest.fixture()
def _clean_registry():
    from app.core.daily_scheduler import _REGISTRY

    _REGISTRY.clear()
    yield
    _REGISTRY.clear()


def test_the_worker_registers_the_daily_job_before_reconciliation(_clean_registry):
    from app import worker
    from app.core.daily_scheduler import registered_job_names

    worker.register_daily_jobs()

    names = registered_job_names()
    assert names.index("parts.location_labels") < names.index("reconciliation.run_all")


def test_reconciliation_reports_a_location_row_naming_no_location(client, db_session, shop):
    seat = a.seat(db_session, shop)
    a.create_stock(client, shop, locations=[{"locationId": seat, "storagePlace": "R1"}], prices=[{"locationId": seat, "purchasePrice": "4.90"}])
    assert reconciliation.run(db_session).orphans_found == 0

    row = db_session.scalars(select(PartsLocation)).one()
    db_session.execute(update(PartsLocation).values(location_id=uuid.uuid4()))
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as alarm:
        reconciliation.run(db_session)
    assert {(orphan.check_label, orphan.source_row_id) for orphan in alarm.value.orphans} == {
        ("parts_location.location_id -> location.id", row.id)
    }


def test_the_export_carries_the_location_rows_the_shelf_and_the_prices():
    exported = {item.table.name for item in PartsExporter().exported_tables()}

    assert {PartsLocation.__tablename__, ArticleLocation.__tablename__, ArticlePrice.__tablename__} <= exported
