"""KAN-1803: two people save the same configuration at the same moment. The first save has read the
row, passed `If-Match` and written, and is not committed yet; the second arrives with the same
`If-Match`. It waits for the first and is then refused as stale (409, the version the first left),
never answered 200 over the first's change. Each of the file's three writes that compare `If-Match`
(the PATCH, «Optionen» and the catalogue re-sync) takes the row's lock with its read. Over HTTP, on
Postgres: two sessions."""

import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.vehicle.models.configuration import VehicleConfiguration
from tests.configuration_test_support import stock_configuration_id
from tests.inventory.test_inventory_purchase_promotes import _auth, _token
from tests.postgres_only import ROW_LOCKS
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock

pytestmark = ROW_LOCKS


def _sends(client, token: str, configuration_id: str, version: int) -> dict:
    headers = _auth(token, **{"If-Match": str(version)})
    return {
        "patch": lambda: client.patch(
            f"/v1/configurations/{configuration_id}", json={"variantName": "Combi RS"}, headers=headers
        ),
        "options": lambda: client.patch(
            f"/v1/configurations/{configuration_id}/options", json={"options": []}, headers=headers
        ),
        "resync": lambda: client.patch(
            f"/v1/configurations/{configuration_id}/resync", json={"fields": ["weightEmptyKg"]}, headers=headers
        ),
    }


@pytest.mark.parametrize("write", ["patch", "options", "resync"])
def test_the_second_of_two_saves_at_the_same_moment_is_refused_as_stale(client, db_session, engine, write):
    token = _token(client)
    configuration_id = stock_configuration_id(db_session, token)
    version = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id)).version
    send = _sends(client, token, configuration_id, version)[write]
    result: dict = {}

    # The first save, as the PATCH makes it: the row read under its lock, the change written, not committed.
    first = Session(bind=engine)
    try:
        row = first.scalar(
            select(VehicleConfiguration)
            .where(VehicleConfiguration.id == uuid.UUID(configuration_id))
            .with_for_update(key_share=True)
        )
        assert row.version == version
        row.variant_name = "Combi Scout"
        row.version += 1
        first.flush()
        second = threading.Thread(target=lambda: result.update(response=send()))
        second.start()
        wait_until_a_backend_waits_on_a_lock(engine, f"the second save ({write}) did not wait for the first")
        first.commit()
        second.join(LOCK_WAIT_SECONDS)
    finally:
        first.close()

    response = result["response"]
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["currentVersion"] == version + 1
    db_session.expire_all()
    kept = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    assert (kept.variant_name, kept.version) == ("Combi Scout", version + 1)


def test_a_save_alone_still_saves(client, db_session):
    token = _token(client)
    configuration_id = stock_configuration_id(db_session, token)
    version = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id)).version

    response = _sends(client, token, configuration_id, version)["patch"]()

    assert response.status_code == 200, response.text
    assert response.json()["variantName"] == "Combi RS"
    assert response.json()["version"] == version + 1
