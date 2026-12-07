"""KAN-927 criterion 1 (FR-I-18; Anto, 2026-12-07, D4 = A: the identAPI's label is the
Energieetikette) — «Energieetikette abrufen» on the stock car: one fresh `energylabel_info`
request, nothing else asked; a year the provider now sends is stored beside the held ones
(ADR-042: a held year is kept); an answer with no label stores nothing; without a Typenschein
or a connection nothing is asked or recorded. Over the real identAPI adapter and the fake
transport (`tests/identapi_support.py`), which records the requests and answers with the
identAPI fixture bodies (`tests/identapi_fixtures.py`: invented values in the shape of auto-i's
public OpenAPI document — KAN-491 keeps real account values out of the repository). On Postgres.
"""

from __future__ import annotations

import uuid

from app.core.audit import list_audit_events
from app.core.auth import AccessRole
from app.integration.models.call_log import IntegrationCallLog
from app.vehicle.models.catalogue_mirror import CatalogueDetail
from app.vehicle.models.energy_rating import ModelVariantEnergyLabel, ModelVariantEnergyRating
from app.vehicle.services import catalogue_details
from app.vehicle.services.energy_rating import get_energy_rating_for_year
from app.vehicle.services.plate import swiss_today
from tests import identapi_fixtures as fix
from tests.catalogue_lookup_support import open_demo_variant
from tests.identapi_support import FakeAutoi
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vehicle.test_catalogue_details_on_open import (
    _bearer,
    _connected,
    _fresh_adapter_state,
    _open,
    _token,
)
from tests.vehicle.test_vehicle_catalogue_entitlements import _make_connection, _make_mock_provider

_fresh = _fresh_adapter_state


def _ratings(db_session, variant_id) -> dict[int, str | None]:
    db_session.expire_all()
    rows = db_session.query(ModelVariantEnergyRating).filter_by(model_variant_id=variant_id)
    return {row.rating_year: row.energy_efficiency_category for row in rows}


@NEEDS_ITS_OWN_CONNECTION
def test_it_asks_the_energy_label_alone_and_stores_a_new_year_beside_the_held_one(db_session, monkeypatch):
    bodies = fix.detail_bodies()
    bodies[fix.ENERGY_LABEL_PATH] = fix.energy_label_body(energy_class="B", year=2024)
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    _open(db_session, s, variant)
    assert _ratings(db_session, variant.id).get(2024) == "b"
    assert 2025 not in _ratings(db_session, variant.id)
    # The provider now also has the new year's label (the A–G scale is recalculated every year).
    s.fake.api_bodies[fix.ENERGY_LABEL_PATH] = fix.body(
        [
            fix.energy_label_body(energy_class="C", year=2024)["data"][0],  # a held year is kept (ADR-042)
            fix.energy_label_body(energy_class="D", year=2025)["data"][0],
        ]
    )
    seen = len(s.fake.api_requests())

    fetch = catalogue_details.reload_energy_label(
        db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id
    )
    result = fetch.states

    assert fetch.asked
    assert [r.path for r in s.fake.api_requests()[seen:]] == [fix.ENERGY_LABEL_PATH]  # nothing else asked
    assert result.state_of(CatalogueDetail.ENERGY_LABEL).state.value == "present"
    ratings = _ratings(db_session, variant.id)
    assert (ratings[2024], ratings[2025]) == ("b", "d")
    labels = {(row.label_year, row.energy_efficiency_category) for row in db_session.query(ModelVariantEnergyLabel)}
    assert (2025, "d") in labels
    events = list_audit_events(
        db_session, entity_type="vehicle_variant_details", entity_id=variant.id, tenant_id=s.connection.tenant_id
    )
    assert [(e.action, e.actor_id) for e in events] == [("reload_energy_label", s.user.id)]


@NEEDS_ITS_OWN_CONNECTION
def test_no_label_at_the_provider_stores_nothing_and_says_present(db_session, monkeypatch):
    bodies = fix.detail_bodies()
    bodies[fix.ENERGY_LABEL_PATH] = fix.body([])
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))

    result = catalogue_details.reload_energy_label(
        db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id
    ).states

    assert result.state_of(CatalogueDetail.ENERGY_LABEL).state.value == "present"
    # Nothing from the label service: no per-gearbox label (the variant's own master data may
    # carry this year's class, as an identification stores it; that is not the label service's).
    assert db_session.query(ModelVariantEnergyLabel).filter_by(model_variant_id=variant.id).count() == 0
    # Only the energy label was asked: the other details stay as they were (never loaded here).
    assert result.state_of(CatalogueDetail.OPTIONS) is None


def test_without_a_connection_nothing_is_asked_or_recorded(db_session):
    from tests.catalogue_lookup_support import see_demo_variant

    variant = see_demo_variant(db_session, "FZ100001")
    tenant_id = uuid.uuid4()

    fetch = catalogue_details.reload_energy_label(db_session, tenant_id=tenant_id, variant=variant, actor_id=uuid.uuid4())

    assert not fetch.asked and fetch.not_asked_reason == catalogue_details.PROVIDER_CONNECTION_REQUIRED
    assert fetch.states.state_of(CatalogueDetail.ENERGY_LABEL) is None
    assert list_audit_events(db_session, entity_type="vehicle_variant_details", entity_id=variant.id, tenant_id=tenant_id) == []


@NEEDS_ITS_OWN_CONNECTION
def test_the_route_is_the_dealer_managers_and_platform_staffs_only(client, db_session):
    provider = _make_mock_provider(db_session)
    tenant_id = uuid.uuid4()
    connection = _make_connection(db_session, provider, tenant_id=tenant_id)
    variant = open_demo_variant(db_session, tenant_id, "FZ100001")
    calls = db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count()
    url = f"/v1/catalogue/variants/{variant.id}/details/energy-label/reload"

    refused = client.post(url, headers=_bearer(_token(tenant_id, manager=False)))
    assert refused.status_code == 403
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == calls

    fetched = client.post(url, headers={**_bearer(_token(tenant_id, manager=True)), "Idempotency-Key": str(uuid.uuid4())})
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["asked"] is True and body["state"]["state"] == "present"
    # The current Swiss year's class, from the stored rating (the demo provider rates the current year).
    rating = get_energy_rating_for_year(db_session, model_variant_id=variant.id, rating_year=swiss_today().year)
    assert body["year"] == swiss_today().year
    assert body["category"] == (rating.energy_efficiency_category if rating else None)
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == calls + 1

    staff = client.post(url, headers=_bearer(_token(tenant_id, manager=False, roles=frozenset({AccessRole.PLATFORM_ADMIN}))))
    assert staff.status_code == 200, staff.text

    unknown = client.post(
        f"/v1/catalogue/variants/{uuid.uuid4()}/details/energy-label/reload", headers=_bearer(_token(tenant_id, manager=True))
    )
    assert unknown.status_code == 404


@NEEDS_ITS_OWN_CONNECTION
def test_without_a_typenschein_nothing_is_asked_or_recorded_and_the_route_says_why(client, db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    for link in list(variant.type_approval_links):
        db_session.delete(link)
    db_session.commit()
    db_session.refresh(variant)
    seen = len(s.fake.api_requests())

    fetch = catalogue_details.reload_energy_label(
        db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id
    )

    assert not fetch.asked and fetch.not_asked_reason == catalogue_details.TYPE_APPROVAL_REQUIRED
    assert len(s.fake.api_requests()) == seen
    assert list_audit_events(
        db_session, entity_type="vehicle_variant_details", entity_id=variant.id, tenant_id=s.connection.tenant_id
    ) == []
    response = client.post(
        f"/v1/catalogue/variants/{variant.id}/details/energy-label/reload",
        headers=_bearer(_token(s.connection.tenant_id, manager=True)),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["asked"] is False and body["notAskedReason"] == catalogue_details.TYPE_APPROVAL_REQUIRED
    assert (body["state"]["state"], body["state"]["note"]) == ("notLoaded", catalogue_details.TYPE_APPROVAL_REQUIRED)
