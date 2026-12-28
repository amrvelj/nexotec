"""KAN-1628 (PRD-Stock FR-I-14; A-RULE-0): a Betrieb sets its own ageing alert thresholds.

Before, the dealership PATCH took any list of whole numbers: zero, negative and repeated days were
stored, and the nightly check dropped the first two without a word. Now a day below 1 is 422
`ageing_alert_threshold_below_one`, a day named twice 422 `ageing_alert_threshold_repeated`; a
list is stored ascending, `[]` means no alerts and null the default 30/60/90. The nightly check
uses what the PATCH stored the next time it runs.
"""

import pytest

from app.core.auth import AccessRole
from app.core.permissions import ModuleCode
from app.inventory.services.ageing_alert import state_crossed_thresholds
from app.platform.organisation.models.dealership import Dealership, DealershipStatus
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from tests.inventory.test_kan926_ageing_alert import _car, _stand, _thresholds_told
from tests.platform.test_dealership import _bearer, _create_dealership, _token


def _patch(client, dealership_id, thresholds, *, version: int = 1):
    return client.patch(
        f"/v1/dealerships/{dealership_id}",
        json={"ageingAlertThresholds": thresholds},
        headers={**_bearer(_token(AccessRole.PLATFORM_ADMIN)), "If-Match": str(version)},
    )


def _read(client, dealership_id):
    return client.get(f"/v1/dealerships/{dealership_id}", headers=_bearer(_token(AccessRole.PLATFORM_ADMIN))).json()


@pytest.mark.parametrize(
    ("thresholds", "reason"),
    [
        ([0], "ageing_alert_threshold_below_one"),
        ([30, -5], "ageing_alert_threshold_below_one"),
        ([30, 60, 30], "ageing_alert_threshold_repeated"),
    ],
)
def test_a_day_below_one_or_named_twice_is_refused(client, thresholds, reason):
    body = _create_dealership(client)

    response = _patch(client, body["id"], thresholds)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"] == {"reason": reason, "field": "ageingAlertThresholds"}
    assert _read(client, body["id"])["ageingAlertThresholds"] is None


def test_the_thresholds_are_stored_ascending(client):
    body = _create_dealership(client)

    response = _patch(client, body["id"], [90, 14, 45])

    assert response.status_code == 200, response.text
    assert response.json()["ageingAlertThresholds"] == [14, 45, 90]


def test_an_empty_list_is_no_alerts_and_null_the_default_again(client):
    body = _create_dealership(client)

    none = _patch(client, body["id"], [])
    assert none.status_code == 200, none.text
    assert none.json()["ageingAlertThresholds"] == []

    default = _patch(client, body["id"], None, version=none.json()["version"])
    assert default.status_code == 200, default.text
    assert default.json()["ageingAlertThresholds"] is None


def _trading(db_session, dealership_id: str) -> Dealership:
    dealership = db_session.get(Dealership, dealership_id)
    dealership.status = DealershipStatus.ACTIVE
    db_session.add(ModuleEntitlement(dealership_id=dealership.id, module=ModuleCode.SALES))
    db_session.commit()
    return dealership


def test_the_next_nightly_check_uses_the_thresholds_the_screen_saved(client, db_session):
    body = _create_dealership(client)
    betrieb = _trading(db_session, body["id"])
    car = _car(db_session, betrieb.id, days=20, checked=19)

    saved = _patch(client, body["id"], [20, 40])
    assert saved.status_code == 200, saved.text

    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, car) == [20]  # not the default's 30, which the car has not reached

    off = _patch(client, body["id"], [], version=saved.json()["version"])
    assert off.status_code == 200, off.text
    _stand(db_session, car, 40)
    db_session.expire_all()
    state_crossed_thresholds(db_session)
    assert _thresholds_told(db_session, car) == [20]  # «Keine Hinweise»: 40 is told no more
