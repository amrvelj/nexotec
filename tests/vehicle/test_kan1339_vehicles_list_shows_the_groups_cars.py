"""KAN-1339 (Anto, 2026-12-22, option A; KAN-1112, 2026-12-15; ADR-043 as amended): the list «Fahrzeuge»
shows only the cars the Betrieb or its group has dealt with. Any other car is still found by its full
VIN or its Stammnummer, and then shows what ADR-043 allows. Browsing the platform's cars ends; looking one up does not.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete

from app.core.auth import create_access_token
from app.core.outbox import OutboxEvent, publish
from app.platform.organisation.models.dealership import DealerGroup, Dealership
from app.vehicle.models.group_vehicle import GroupVehicle
from app.vehicle.models.vehicle_history import OdometerSource
from app.vehicle.services.group_vehicle import CONSUMERS, PARTY_LINKED
from app.vehicle.services.merge import merge_vehicles
from app.vehicle.services.vehicle_history import record_odometer_reading
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.dealership_support import valid_uid
from tests.group_vehicle_support import known_to_group, projection_filled
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.plate_support import seed_plate

SEARCH = "/v1/vehicle-mdm/search"
OURS_VIN = "WVWZZZ1KZAW133901"
THEIRS_VIN = "WVWZZZ1KZAW133902"


def _headers(dealership: Dealership) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=dealership.dealer_group_id,
        roles=frozenset(), is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _sister_of(db_session, dealership: Dealership) -> Dealership:
    sister = Dealership(
        **{
            column.key: getattr(dealership, column.key)
            for column in Dealership.__table__.columns
            if column.key not in ("id", "uid", "created_at", "updated_at")
        },
        uid=valid_uid(),
    )
    db_session.add(sister)
    db_session.commit()
    return sister


def _search(client, dealership: Dealership, **params) -> dict:
    response = client.get(SEARCH, params={"q": "", **params}, headers=_headers(dealership))
    assert response.status_code == 200, response.text
    return response.json()


def _listed(client, dealership: Dealership, **params) -> list[str]:
    page = _search(client, dealership, **params)["filtered"]
    assert page["total"] == len(page["items"])
    return sorted(item["vin"] for item in page["items"])


@pytest.fixture
def garages(db_session):
    """Our Betrieb and another group's, one car each; the projection is filled."""

    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    our_car = create_vehicle_mdm(db_session, vin=OURS_VIN, catalogue_variant_id=None)
    their_car = create_vehicle_mdm(db_session, vin=THEIRS_VIN, catalogue_variant_id=None)
    known_to_group(db_session, ours.dealer_group_id, our_car.id)
    known_to_group(db_session, theirs.dealer_group_id, their_car.id)
    projection_filled(db_session)
    return ours, theirs, our_car, their_car


def test_the_list_and_its_count_hold_only_the_groups_cars(client, garages):
    ours, theirs, _our_car, _their_car = garages

    assert _listed(client, ours) == [OURS_VIN]
    assert _listed(client, theirs) == [THEIRS_VIN]


def test_free_text_part_of_a_vin_and_a_filter_stay_inside_the_groups_cars(client, garages):
    ours, *_ = garages

    assert _listed(client, ours, q="WVWZZZ1KZAW1339") == [OURS_VIN]
    assert _listed(client, ours, q=THEIRS_VIN[-6:]) == []
    assert _listed(client, ours, filter="vin:contains:1339") == [OURS_VIN]


def test_a_car_of_a_sister_betrieb_is_in_the_groups_list(client, db_session, garages):
    """«The cars the user's group has dealt with» (Anto, 2026-12-15), whether or not the group's
    contact-read switch (ADR-030) is on: the list says neither which Betrieb nor why."""

    ours, _theirs, _our_car, _their_car = garages
    assert db_session.get(DealerGroup, ours.dealer_group_id).group_read_enabled is False

    assert _listed(client, _sister_of(db_session, ours)) == [OURS_VIN]


def test_any_other_car_is_found_by_its_full_vin_with_what_adr_043_allows(client, db_session, garages):
    ours, theirs, _our_car, their_car = garages
    record_odometer_reading(
        db_session, vehicle_id=their_car.id, value=48_500, reading_date=dt.date(2026, 11, 1),
        source=OdometerSource.MANUAL, recording_tenant_id=theirs.id,
    )

    found = _search(client, ours, q=THEIRS_VIN.lower())

    assert found["resolved"]["id"] == str(their_car.id)
    assert found["filtered"]["items"] == []
    opened = client.get(f"/v1/vehicle-mdm/{their_car.id}", headers=_headers(ours))
    assert (opened.status_code, opened.json()["vin"]) == (200, THEIRS_VIN)
    readings = client.get(f"/v1/vehicle-mdm/{their_car.id}/odometer-readings", headers=_headers(ours))
    assert [reading["value"] for reading in readings.json()] == [48_500]
    # Looking it up touched nothing: it is still not one of our cars.
    assert _listed(client, ours) == [OURS_VIN]


def test_a_plate_of_the_groups_register_still_finds_its_car(client, db_session, garages):
    ours, _theirs, our_car, _their_car = garages
    seed_plate(
        db_session, vehicle_id=our_car.id, group_id=ours.dealer_group_id, plate="ZH 133901",
        valid_from=dt.date(2020, 1, 1), recording_tenant_id=ours.id,
    )
    db_session.commit()

    assert _search(client, ours, q="ZH 133901")["resolved"]["id"] == str(our_car.id)


def test_a_stammnummer_still_finds_any_car_in_the_search_box_and_the_lookup(client, db_session, garages):
    """Like the full VIN (ADR-043). A vehicle number no longer does (KAN-1672,
    `test_kan1672_vehicle_number_finds_the_groups_cars.py`); part of one filters the group's list."""

    ours, _theirs, _our_car, their_car = garages
    their_car.stammnummer = "683535588"
    db_session.commit()

    found = _search(client, ours, q="683.535.588")
    assert found["resolved"]["id"] == str(their_car.id)
    assert found["filtered"]["items"] == []
    looked_up = client.get("/v1/vehicle-mdm/lookup", params={"stammnummer": "683535588"}, headers=_headers(ours))
    assert (looked_up.status_code, looked_up.json()["vin"]) == (200, THEIRS_VIN)
    assert _listed(client, ours, q="F-") == [OURS_VIN]
    # Looking it up touched nothing: it is still not one of our cars.
    assert _listed(client, ours) == [OURS_VIN]


# --- what brings a car into the list ----------------------------------------------------------


@pytest.mark.parametrize("vin", ["WVWZZZ1KZAW133909", THEIRS_VIN], ids=["a new car", "one another dealer entered"])
def test_neues_fahrzeug_brings_the_car_into_the_list(client, garages, vin):
    ours, *_ = garages

    response = client.post("/v1/vehicle-mdm", json={"vin": vin}, headers=_headers(ours))

    assert response.status_code == 200, response.text
    assert _listed(client, ours) == sorted([OURS_VIN, vin])


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("plates", {"plate": "ZH 133902", "canton": "ZH", "validFrom": "2026-12-01"}),
        ("odometer-readings", {"value": 51_000, "readingDate": "2026-12-01", "source": "manual"}),
        ("accessories", {"accessoryType": "winter_wheels", "validFrom": "2026-12-01"}),
    ],
)
def test_what_the_betrieb_records_on_a_car_brings_it_into_the_list(client, garages, path, body):
    ours, _theirs, _our_car, their_car = garages

    response = client.post(f"/v1/vehicle-mdm/{their_car.id}/{path}", json=body, headers=_headers(ours))

    assert response.status_code == 201, response.text
    assert _listed(client, ours) == [OURS_VIN, THEIRS_VIN]


@pytest.mark.parametrize("event_type", sorted(CONSUMERS))
def test_a_fact_no_consumer_has_seen_yet_already_counts(client, db_session, garages, event_type):
    """Staging runs no worker, and a car just bought is not missing for the outbox's delay."""

    ours, _theirs, _our_car, their_car = garages
    publish(
        db_session,
        OutboxEvent(
            event_type=event_type, producer="test", aggregate_type="test", aggregate_id=uuid.uuid4(),
            tenant_id=ours.dealer_group_id if event_type == PARTY_LINKED else ours.id,
            payload={"vehicleId": str(their_car.id)},
        ),
    )
    db_session.commit()

    assert _listed(client, ours) == [OURS_VIN, THEIRS_VIN]


def test_another_groups_pending_fact_brings_nothing_into_ours(client, db_session, garages):
    ours, theirs, our_car, _their_car = garages
    publish(
        db_session,
        OutboxEvent(
            event_type="valuation.created", producer="test", aggregate_type="test", aggregate_id=uuid.uuid4(),
            tenant_id=theirs.id, payload={"vehicleId": str(our_car.id)},
        ),
    )
    db_session.commit()

    assert _listed(client, ours) == [OURS_VIN]


def test_a_merge_brings_the_survivor_into_the_list_of_the_group_that_knew_the_duplicate(client, db_session, garages):
    ours, theirs, our_car, their_car = garages

    merge_vehicles(db_session, survivor_id=their_car.id, duplicate_id=our_car.id, actor_id=uuid.uuid4())

    assert _listed(client, ours) == [THEIRS_VIN]
    assert _listed(client, theirs) == [THEIRS_VIN]


# --- between the deploy and the first fill ----------------------------------------------------


def test_before_the_first_fill_the_list_holds_the_groups_own_rows_and_nobody_elses(client, db_session):
    """The list is not empty after a deploy, and never falls back to the whole register."""

    ours, theirs = _make_dealership(db_session), _make_dealership(db_session)
    cars = {
        name: create_vehicle_mdm(db_session, vin=f"WVWZZZ1KZAW13391{n}", catalogue_variant_id=None)
        for n, name in enumerate(("our plate", "their plate", "nobody's"))
    }
    for name, garage in (("our plate", ours), ("their plate", theirs)):
        seed_plate(
            db_session, vehicle_id=cars[name].id, group_id=garage.dealer_group_id, plate="ZH 133911",
            valid_from=dt.date(2020, 1, 1), recording_tenant_id=garage.id,
        )
    db_session.execute(delete(GroupVehicle))  # the rows were written before the projection existed
    db_session.commit()

    assert _listed(client, ours) == [cars["our plate"].vin]
    projection_filled(db_session)
    assert _listed(client, ours) == []
