"""KAN-869 (decision 7, KAN-814 criterion 2; Anto, 2026-11-29 and 2026-11-30): a user whose only
role is `technician` reads no stock item, sales deal, offer or contract, and no valuation — each
route answers 403 — while every other role, a technician who also sells, and the manager read them
as before; contacts, vehicle MDM and configurations stay open to him. The publishing profile,
open to him until KAN-914, is the Betriebs-Admin's to read (D-A-51).
End to end through the real routes (the route walk is
`tests/architecture/test_technician_reads_no_money.py`)."""

from __future__ import annotations

import pytest

from app.core.auth import AccessRole
from tests.aftersales.service_order_support import headers, make_betrieb

MONEY_ROUTES = [
    "/v1/inventory/stock-items",
    "/v1/inventory/groups/mine/stock-items",
    "/v1/sales/deals",
    "/v1/sales/offers",
    "/v1/sales/contracts",
    "/v1/valuations",
]


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.mark.parametrize("path", MONEY_ROUTES)
def test_a_technician_only_user_reads_no_money_row(client, betrieb, path):
    response = client.get(path, headers=headers(betrieb, AccessRole.TECHNICIAN))
    assert response.status_code == 403, response.text


# The group list needs the token's dealer group to exist, which the test token's does not; its
# refusal for the technician is asserted above, the read for the others by the inventory suite.
@pytest.mark.parametrize("path", [path for path in MONEY_ROUTES if "/groups/" not in path])
@pytest.mark.parametrize(
    "roles, manager",
    [
        ((AccessRole.SALES,), False),
        ((AccessRole.AFTERSALES,), False),
        ((AccessRole.TECHNICIAN, AccessRole.SALES), False),  # a technician who also sells
        ((AccessRole.TECHNICIAN,), True),  # the manager reads everything his Betrieb holds
    ],
)
def test_every_other_role_still_reads_the_money_rows(client, betrieb, path, roles, manager):
    response = client.get(path, headers=headers(betrieb, *roles, manager=manager))
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("path", ["/v1/contacts", "/v1/vehicle-mdm/search?q=WVW"])
def test_the_technician_keeps_contacts_and_vehicle_mdm(client, betrieb, path):
    response = client.get(path, headers=headers(betrieb, AccessRole.TECHNICIAN))
    assert response.status_code == 200, response.text


def test_the_publishing_profile_is_no_longer_the_technicians_to_read(client, betrieb):
    response = client.get(f"/v1/dealerships/{betrieb.id}/publishing-profile/effective", headers=headers(betrieb, AccessRole.TECHNICIAN))
    assert response.status_code == 403, response.text
