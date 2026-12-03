"""KAN-919: a Vehicle Build answer is grouped by registered car before it is
shown. Several rows naming one car (one Stammnummer, one Typenschein) are
that car's trims — a choice of variant, never a Wechselschild; a
Wechselschild is only several cars. The car's VIN rides along wherever the
answer carries one, the plate cache included (Anto, 2026-12-03).

Every value here is invented (`test_no_real_provider_account_values.py`).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from app.integration.models.call_log import IntegrationCallLog
from app.integration.services import resilience
from app.vehicle.models.plate_lookup_cache import PlateLookupCacheEntry
from app.vehicle.services import identification as svc
from app.vehicle.services.identification_types import IdentificationNote, IdentificationOutcome
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_provider_code_map_seed import _seed_migration

PLATE = "ZH911001"
STAMMNUMMER = "900911001"
PLATE_PATH = f"/vehiclebuild/licenseplate/{PLATE}"
VRN_PATH = f"/vehiclebuild/vrn/{STAMMNUMMER}"
CAR_VIN = "TESTVIN0000000911"  # the fixture car's invented VIN


@pytest.fixture(autouse=True)
def _fresh_adapter_state():
    yield
    fx.uninstall()
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


def _connected(db_session, monkeypatch, fake: FakeAutoi):
    s = fx.connected(db_session, monkeypatch, fake=fake)
    _seed_migration()._seed(db_session.connection())
    db_session.commit()
    return s


def _identify(db_session, s, query: str):
    return svc.identify(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, query=query)


def _calls(db_session, operation: str) -> int:
    return db_session.scalar(
        select(func.count()).select_from(IntegrationCallLog).where(IntegrationCallLog.capability == operation)
    )


def _trims(**car):
    """One registered car answered as three rows, one per candidate variant."""

    return [
        fix.built_vehicle(**car),
        fix.built_vehicle(fzkey="01911002", version="2.0 TDI Avant", edition=None, **car),
        fix.built_vehicle(fzkey="01911003", version="2.0 TDI Avant S", edition="S", **car),
    ]


def _conflict_events(db_session) -> int:
    return db_session.scalar(
        select(func.count()).select_from(OutboxMessage).where(OutboxMessage.event_type == "vehicle.plate_lookup.conflicted")
    )


def test_one_car_with_several_variants_is_a_trim_choice_not_a_wechselschild(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body(_trims())}))

    result = _identify(db_session, s, PLATE)

    assert result.outcome is IdentificationOutcome.VARIANTS
    assert [v.variant_name for v in result.variants] == ["2.0 TDI Avant quattro", "2.0 TDI Avant", "2.0 TDI Avant S"]
    assert result.plate_records == [] and result.plate_records_interchangeable is False
    assert result.best_match_available is False, "the provider named the candidates: no FahrzeugeMatch"
    assert (result.observed.stammnummer, result.observed.type_approval_number) == (STAMMNUMMER, fix.DEMO_TYPE_APPROVAL)
    assert result.observed.first_registration_date == dt.date(2022, 5, 17)
    assert result.observed.vin == CAR_VIN
    assert _calls(db_session, "vehiclebuild") == 1 and _calls(db_session, "vehiclecatalog") == 0
    assert db_session.scalar(select(func.count()).select_from(PlateLookupCacheEntry)) == 3
    assert _conflict_events(db_session) == 0


def test_a_cached_trim_choice_is_the_same_trim_choice_with_the_vin(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body(_trims())}))
    first = _identify(db_session, s, PLATE)

    again = _identify(db_session, s, PLATE)

    assert IdentificationNote.PLATE_CACHE_HIT in again.notes
    assert again.outcome is IdentificationOutcome.VARIANTS
    assert [v.catalogue_variant_id for v in again.variants] == [v.catalogue_variant_id for v in first.variants]
    assert again.observed.vin == CAR_VIN, "the cache keeps the VIN (Anto, 2026-12-03)"
    assert len(s.fake.api_requests_to(PLATE_PATH)) == 1 and _calls(db_session, "vehiclecatalog") == 0


def test_a_single_cached_car_carries_its_vin(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body([fix.built_vehicle()])}))
    assert _identify(db_session, s, PLATE).observed.vin == CAR_VIN
    (row,) = db_session.scalars(select(PlateLookupCacheEntry)).all()
    assert row.vin == CAR_VIN

    again = _identify(db_session, s, PLATE)

    assert IdentificationNote.PLATE_CACHE_HIT in again.notes and again.observed.vin == CAR_VIN


def test_a_stammnummer_answered_with_several_variants_is_a_trim_choice_with_the_vin(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={VRN_PATH: fix.body(_trims())}))

    result = _identify(db_session, s, STAMMNUMMER)

    assert result.outcome is IdentificationOutcome.VARIANTS and len(result.variants) == 3
    assert result.plate_records == [] and result.observed.vin == CAR_VIN
    assert db_session.scalar(select(func.count()).select_from(PlateLookupCacheEntry)) == 0, "a vrn answer never fills it"


def test_a_wechselschild_whose_one_car_has_two_variants_offers_each_car_with_its_variants(db_session, monkeypatch):
    second_car = fix.built_vehicle(
        vrn="900.911.002", vin="TESTVIN0000000922", fzkey="01911009", typeApprovalNr="1ZZ912", version="1.5 TSI"
    )
    first_car = _trims()[:2]
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body([*first_car, second_car])}))

    result = _identify(db_session, s, PLATE)

    assert result.outcome is IdentificationOutcome.PLATE_RECORDS and result.variants == []
    assert result.plate_records_interchangeable is True and result.plate_records_conflict is False
    one, two = result.plate_records
    assert one.stammnummer == STAMMNUMMER and two.stammnummer == "900911002"
    assert [v.variant_name for v in one.variants] == ["2.0 TDI Avant quattro", "2.0 TDI Avant"] and one.variant is None
    assert [v.variant_name for v in two.variants] == ["1.5 TSI"] and two.variant == two.variants[0]
    assert (one.vin, two.vin) == (CAR_VIN, "TESTVIN0000000922")

    cached = _identify(db_session, s, PLATE)
    assert IdentificationNote.PLATE_CACHE_HIT in cached.notes
    assert [[v.catalogue_variant_id for v in r.variants] for r in cached.plate_records] == [
        [v.catalogue_variant_id for v in r.variants] for r in result.plate_records
    ]
    assert [r.vin for r in cached.plate_records] == [CAR_VIN, "TESTVIN0000000922"]


def test_rows_hiding_stammnummer_and_vin_are_one_car_by_typenschein_and_first_registration(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body(_trims(vrn=None, vin=None))}))

    result = _identify(db_session, s, PLATE)

    assert result.outcome is IdentificationOutcome.VARIANTS and len(result.variants) == 3
    assert result.observed.stammnummer is None and result.observed.vin is None


def test_a_car_whose_rows_disagree_on_the_vin_carries_none(db_session, monkeypatch):
    rows = _trims()
    rows[1]["vin"] = "TESTVIN0000000933"
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body(rows)}))

    result = _identify(db_session, s, PLATE)

    assert result.outcome is IdentificationOutcome.VARIANTS and result.observed.vin is None


def test_a_conflict_offers_each_side_once_with_its_variants_and_is_reported(db_session, monkeypatch):
    """One Stammnummer under two Typenscheine stays the picker with its event
    (ADR-039) — grouping never hides a contradiction, and a side answered as
    two rows is one record with two variants, not two identical rows."""

    rows = [
        *_trims()[:2],
        fix.built_vehicle(fzkey="01911009", typeApprovalNr="1ZZ912", version="1.5 TSI"),
    ]
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body(rows)}))

    result = _identify(db_session, s, PLATE)

    assert result.outcome is IdentificationOutcome.PLATE_RECORDS and result.plate_records_conflict is True
    assert result.plate_records_interchangeable is False
    one, two = result.plate_records
    assert (one.type_approval_number, two.type_approval_number) == (fix.DEMO_TYPE_APPROVAL, "1ZZ912")
    assert [v.variant_name for v in one.variants] == ["2.0 TDI Avant quattro", "2.0 TDI Avant"] and one.variant is None
    assert [v.variant_name for v in two.variants] == ["1.5 TSI"]
    assert _conflict_events(db_session) == 1
    (event,) = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "vehicle.plate_lookup.conflicted")
    ).all()
    assert event.payload["records"] == [
        {"stammnummer": STAMMNUMMER, "typeApprovalNumber": fix.DEMO_TYPE_APPROVAL},
        {"stammnummer": STAMMNUMMER, "typeApprovalNumber": "1ZZ912"},
    ], "each side of the contradiction once"


def test_a_vin_longer_than_any_vin_is_shown_but_never_breaks_the_cache(db_session, monkeypatch):
    too_long = "TESTVIN00000009110"  # 18 characters: not a VIN
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body([fix.built_vehicle(vin=too_long)])}))

    assert _identify(db_session, s, PLATE).observed.vin == too_long

    (row,) = db_session.scalars(select(PlateLookupCacheEntry)).all()
    assert row.vin is None, "the car is cached without it"
    again = _identify(db_session, s, PLATE)
    assert IdentificationNote.PLATE_CACHE_HIT in again.notes and len(s.fake.api_requests_to(PLATE_PATH)) == 1


def test_the_api_carries_each_records_variants_and_vin(client, db_session, monkeypatch):
    second_car = fix.built_vehicle(vrn="900.911.002", vin=None, fzkey="01911009", typeApprovalNr="1ZZ912", version="1.5 TSI")
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={PLATE_PATH: fix.body([*_trims()[:2], second_car])}))
    token = create_access_token(
        user_id=s.user.id, tenant_id=s.connection.tenant_id, group_id=uuid.uuid4(), roles=frozenset({AccessRole.SALES}),
        is_dealer_manager=True,
    )

    response = client.get("/v1/vehicle-identification", params={"q": PLATE}, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200, response.text
    records = response.json()["plateRecords"]
    assert [r["vin"] for r in records] == [CAR_VIN, None]
    assert [len(r["variants"]) for r in records] == [2, 1]
    assert records[0]["variant"] is None and records[1]["variant"]["variantName"] == "1.5 TSI"
