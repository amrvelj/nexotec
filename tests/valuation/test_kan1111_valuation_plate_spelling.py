"""KAN-1111 — a valuation's plate in one spelling.

A valuation kept its Kontrollschild as typed («ZH348117», «zh-348 117»), and
the list search compared the raw text, so «ZH 348117» did not find a
valuation stored as «ZH348117» and the other way round. A Swiss plate is now
stored in the register's spelling («ZH 348117»; `normalise_kontrollschild`),
anything else as typed; the search compares both sides compacted, so a row
stored before the rule is found too."""

import uuid

import pytest
from sqlalchemy import update

from app.core.auth import AccessRole, create_access_token
from app.core.validators import normalise_plate_spelling
from app.valuation.models.valuation import Valuation
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("ZH348117", "ZH 348117"),
        ("zh 348 117", "ZH 348117"),
        ("ZH-348.117", "ZH 348117"),
        ("  be 1  ", "BE 1"),
        ("ZH 012345", "ZH 012345"),  # a leading zero is no Swiss plate: as typed
        ("XX 123", "XX 123"),  # no canton: as typed
        ("D-M 1234", "D-M 1234"),  # a foreign plate: as typed
        ("ZH 1234567", "ZH 1234567"),  # seven digits: as typed
        ("   ", None),
        (None, None),
    ],
)
def test_a_swiss_plate_takes_the_registers_spelling_anything_else_stays_as_typed(typed, stored):
    assert normalise_plate_spelling(typed) == stored


def _token() -> str:
    tenant_id = uuid.uuid4()
    return create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )


def _create(client, token: str, plate: str) -> dict:
    response = client.post(
        "/v1/valuations",
        json={
            "vin": unique_vin(),
            "vehicleMake": "VW",
            "vehicleModel": "Golf",
            "vehiclePlate": plate,
            "finalOffer": "500.00",
            "source": "manual",
            "validForDays": 30,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _search(client, token: str, q: str) -> list[str]:
    response = client.get("/v1/valuations", params={"q": q}, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


def test_a_valuation_stores_its_swiss_plate_in_the_registers_spelling(client):
    token = _token()
    assert _create(client, token, "zh348117")["vehiclePlate"] == "ZH 348117"
    assert _create(client, token, "D-M 1234")["vehiclePlate"] == "D-M 1234"


@pytest.mark.parametrize("q", ["ZH 348117", "ZH348117", "zh-348 117", "348 117", "ZH 348"])
def test_the_search_finds_a_plate_in_any_spelling(client, q):
    token = _token()
    found = _create(client, token, "ZH348117")
    _create(client, token, "BE 1")
    assert _search(client, token, q) == [found["id"]]


def test_the_search_finds_a_row_stored_before_the_spelling_rule(client, db_session):
    """A valuation written before KAN-1111 keeps its plate as typed (its rewrite is Anto's
    question on the ticket); the search finds it in the register's spelling all the same."""

    token = _token()
    found = _create(client, token, "ZH 348117")
    db_session.execute(update(Valuation).where(Valuation.id == uuid.UUID(found["id"])).values(vehicle_plate="zh-348117"))
    db_session.commit()
    assert _search(client, token, "ZH 348117") == [found["id"]]
