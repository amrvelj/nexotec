"""KAN-1033 — a valuation's copy of its configuration's label
(`valuation.configuration_label`, rule 2's three-column pattern) follows the
configuration within a day: the nightly `valuation.configuration_labels` job
re-reads it through `vehicle.public.get_configuration_labels`, with the rules
of the other label jobs (events-worker.md) — `version` not bumped, a current
label only restamped, a held row skipped, a configuration of another Betrieb
left alone (ADR-029) — and its age is the gauge
`dms.label.age_seconds{label="valuation.configuration"}`. The appraised car's
own columns (ADR-066) are never touched. On Postgres.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app import worker
from app.core.daily_scheduler import _REGISTRY, registered_job_names
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.public import oldest_valuation_configuration_label_age_seconds
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.configuration_label import refresh_configuration_labels
from app.valuation.services.valuation import create_valuation
from app.vehicle.services import configuration as configuration_service
from tests.contact.test_contact_vehicle_party_close_rule import _postgres_only
from tests.inventory.test_inventory_purchase_configuration_vin import _configuration, _tenant_of
from tests.inventory.test_inventory_purchase_promotes import _token
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin

_SAID_TWICE = "Volkswagen Golf Golf GTI"  # the label before KAN-1028
_CURRENT = "Volkswagen Golf GTI"


def _name_configuration(db, token: str, configuration_id: str, variant: str = "GTI") -> None:
    configuration = configuration_service.get_configuration_or_404(
        db, tenant_id=_tenant_of(token), configuration_id=uuid.UUID(configuration_id)
    )
    configuration.brand_display_name = "Volkswagen"
    configuration.model_group_name = "Golf"
    configuration.variant_name = variant
    db.commit()


def _valuation(db, tenant_id: uuid.UUID, configuration_id: str, *, hours_ago: int = 30) -> uuid.UUID:
    """A valuation naming `configuration_id`, its copy of the label stale since `hours_ago`."""

    row = create_valuation(
        db,
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        data=ValuationCreate(
            vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf", vehicle_trim="GTI",
            source=ValuationSource.MANUAL, final_offer=Decimal("12000.00"),
        ),
        actor_id=uuid.uuid4(),
    )
    then = dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours_ago)
    row.configuration_id = uuid.UUID(configuration_id)
    row.configuration_label = _SAID_TWICE
    row.configuration_label_refreshed_at = then
    row.updated_at = then
    db.commit()
    return row.id


def _row(db, valuation_id: uuid.UUID) -> Valuation:
    db.expire_all()
    return db.get(Valuation, valuation_id)


def _configured(client, db_session) -> tuple[str, str]:
    token = _token(client)
    configuration_id = _configuration(db_session, token, vin=None)
    _name_configuration(db_session, token, configuration_id)
    return token, configuration_id


def test_the_label_said_twice_is_corrected_by_the_nightly_job(client, db_session):
    token, configuration_id = _configured(client, db_session)
    valuation_id = _valuation(db_session, _tenant_of(token), configuration_id)
    before = _row(db_session, valuation_id)
    version, make, model, trim = before.version, before.vehicle_make, before.vehicle_model, before.vehicle_trim

    assert refresh_configuration_labels(db_session) == 1

    row = _row(db_session, valuation_id)
    assert row.configuration_label == _CURRENT
    assert row.configuration_label_refreshed_at.replace(tzinfo=dt.UTC) > dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)
    assert row.version == version  # a copy no client writes: an open valuation stays saveable
    assert (row.vehicle_make, row.vehicle_model, row.vehicle_trim) == (make, model, trim)  # ADR-066


def test_a_current_label_is_only_restamped(client, db_session):
    token, configuration_id = _configured(client, db_session)
    valuation_id = _valuation(db_session, _tenant_of(token), configuration_id)
    refresh_configuration_labels(db_session)
    row = _row(db_session, valuation_id)
    row.configuration_label_refreshed_at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=30)
    db_session.commit()
    updated_at = _row(db_session, valuation_id).updated_at

    assert refresh_configuration_labels(db_session) == 0

    row = _row(db_session, valuation_id)
    assert row.configuration_label == _CURRENT
    assert row.updated_at == updated_at
    assert row.configuration_label_refreshed_at.replace(tzinfo=dt.UTC) > dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5)


def test_a_configuration_of_another_betrieb_is_left_alone(client, db_session):
    _, configuration_id = _configured(client, db_session)
    other_betrieb = _tenant_of(_token(client))  # a second dealer, with its own tenant
    valuation_id = _valuation(db_session, other_betrieb, configuration_id)

    assert refresh_configuration_labels(db_session) == 0
    assert _row(db_session, valuation_id).configuration_label == _SAID_TWICE


def test_the_job_walks_more_than_one_batch(client, db_session, monkeypatch):
    from app.valuation.services import configuration_label

    monkeypatch.setattr(configuration_label, "_BATCH", 1)
    token, configuration_id = _configured(client, db_session)
    tenant_id = _tenant_of(token)
    ids = [_valuation(db_session, tenant_id, configuration_id) for _ in range(3)]

    assert refresh_configuration_labels(db_session) == 3
    assert {_row(db_session, i).configuration_label for i in ids} == {_CURRENT}


def test_label_age_is_none_without_a_configuration_then_the_stalest(client, db_session):
    assert oldest_valuation_configuration_label_age_seconds(db_session) is None

    token, configuration_id = _configured(client, db_session)
    _valuation(db_session, _tenant_of(token), configuration_id, hours_ago=30)

    age = oldest_valuation_configuration_label_age_seconds(db_session)
    assert 30 * 3600 <= age < 31 * 3600


def test_the_worker_heartbeat_records_the_valuation_configuration_label_age(client, db_session, monkeypatch):
    recorded = {}
    monkeypatch.setattr(worker, "record_label_age_seconds", lambda label, s: recorded.__setitem__(label, s))
    token, configuration_id = _configured(client, db_session)
    _valuation(db_session, _tenant_of(token), configuration_id)

    worker._heartbeat(db_session, worker.InProcessTransport(lambda: db_session))

    assert recorded["valuation.configuration"] is not None


@pytest.fixture
def _clean_registry():
    _REGISTRY.clear()
    yield
    _REGISTRY.clear()


def test_the_worker_registers_the_refresh_with_the_label_jobs_before_reconciliation(_clean_registry):
    worker.register_daily_jobs()
    names = registered_job_names()
    assert names.index("inventory.configuration_labels") < names.index("valuation.configuration_labels")
    assert names.index("valuation.configuration_labels") < names.index("reconciliation.run_all")


def test_a_valuation_another_writer_holds_is_skipped_until_the_next_night(engine, client, db_session):
    _postgres_only(engine)
    token, configuration_id = _configured(client, db_session)
    tenant_id = _tenant_of(token)
    held = _valuation(db_session, tenant_id, configuration_id)
    free = _valuation(db_session, tenant_id, configuration_id)

    holder = sessionmaker(bind=engine)()
    try:
        holder.execute(text("SELECT id FROM valuation WHERE id = :id FOR NO KEY UPDATE"), {"id": held})
        job_db = sessionmaker(bind=engine)()
        try:
            job_db.execute(text("SET lock_timeout = '3s'"))  # a job that waited would fail here, not hang
            refresh_configuration_labels(job_db)
        finally:
            job_db.close()
    finally:
        holder.rollback()
        holder.close()

    assert _row(db_session, free).configuration_label == _CURRENT
    assert _row(db_session, held).configuration_label == _SAID_TWICE

    refresh_configuration_labels(db_session)  # the next night
    assert _row(db_session, held).configuration_label == _CURRENT
