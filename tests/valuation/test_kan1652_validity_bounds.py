"""KAN-1652 — a valuation is valid for 1 to 365 days. With 0 or minus ten it had expired before it
was made. The SPA's field refuses the same bounds (`valuationValidity.ts`), held equal here."""

import re
import uuid
from pathlib import Path

import pytest

from app.core.auth import AccessRole, create_access_token
from app.valuation.schemas.valuation import (
    DEFAULT_VALIDITY_DAYS,
    MAX_VALIDITY_DAYS,
    MIN_VALIDITY_DAYS,
    ValuationCreate,
)
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin

_DIALOG_BOUNDS = Path(__file__).resolve().parents[2] / "frontend/apps/dms/src/modules/valuation/valuationValidity.ts"


@pytest.fixture
def headers():
    tenant_id = uuid.uuid4()
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}"}


def _body(**changes: object) -> dict[str, object]:
    return {"vin": unique_vin(), "vehicleMake": "VW", "vehicleModel": "Golf", "finalOffer": "1000.00", **changes}


@pytest.mark.parametrize("days", [0, -10, 366])
def test_a_validity_outside_the_bounds_is_refused_at_its_field(client, headers, days):
    refused = client.post("/v1/valuations", json=_body(validForDays=days), headers=headers)

    assert refused.status_code == 422, refused.text
    assert "validForDays" in refused.text
    assert client.get("/v1/valuations", headers=headers).json()["items"] == []


@pytest.mark.parametrize("days", [1, 365])
def test_the_bounds_themselves_are_taken(client, headers, days):
    created = client.post("/v1/valuations", json=_body(validForDays=days), headers=headers)

    assert created.status_code == 201, created.text
    assert created.json()["status"] == "valid"


def test_a_caller_that_sends_no_validity_gets_the_default(client, headers):
    created = client.post("/v1/valuations", json=_body(), headers=headers)

    assert created.status_code == 201, created.text
    assert ValuationCreate.model_fields["valid_for_days"].default == DEFAULT_VALIDITY_DAYS


def test_the_dialogs_bounds_are_the_requests():
    source = _DIALOG_BOUNDS.read_text(encoding="utf-8")
    shown = {name: int(value) for name, value in re.findall(r"export const (\w+) = (\d+)\n", source)}

    assert shown == {
        "MIN_VALIDITY_DAYS": MIN_VALIDITY_DAYS,
        "MAX_VALIDITY_DAYS": MAX_VALIDITY_DAYS,
        "DEFAULT_VALIDITY_DAYS": DEFAULT_VALIDITY_DAYS,
    }
    declared = ValuationCreate.model_json_schema(by_alias=True)["properties"]["validForDays"]
    assert (declared["minimum"], declared["maximum"]) == (MIN_VALIDITY_DAYS, MAX_VALIDITY_DAYS)
