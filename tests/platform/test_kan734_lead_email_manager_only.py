"""KAN-734 (Anto, 2026-11-15, KAN-225 Q3 A): a location's lead e-mail has one
rule on both screens — the manager only. Since KAN-914 (D-A-49) the inventory
role writes nothing of the publishing profile, so the rule is the row's own gate."""

import uuid

from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.platform.organisation.models.dealership import Location
from tests.platform.test_dealership import _create_dealership
from tests.platform.test_kan225_publishing_profile import _manager, _profile, _role, _seat, _url

_ROUTING = {"leadPhone": "+41 44 000 00 00", "createsTask": True, "recipientRole": "sales"}


def _put_routing(client, dealership_id: str, location_id: str, body: dict, headers: dict):
    version = _profile(client, dealership_id)["version"]
    return client.put(
        _url(dealership_id, f"/locations/{location_id}/lead-routing"),
        json=body,
        headers={**headers, "If-Match": str(version)},
    )


def _patch_location(client, dealership_id: str, location: dict, body: dict, headers: dict):
    return client.patch(
        f"/v1/dealerships/{dealership_id}/locations/{location['id']}",
        json=body,
        headers={**headers, "If-Match": str(location["version"])},
    )


def test_the_inventory_role_writes_nothing_on_the_publishing_screen(client, db_session):
    """KAN-914 (D-A-49): the whole PUT is the manager's, whether the e-mail changes or not."""

    dealership_id = _create_dealership(client)["id"]
    seat = _seat(client, dealership_id)
    inventory = _role(dealership_id, AccessRole.INVENTORY)
    profile_before = _profile(client, dealership_id)

    for lead_email in ("leads@garage-muster.ch", seat["leadEmail"]):
        refused = _put_routing(client, dealership_id, seat["id"], {**_ROUTING, "leadEmail": lead_email}, inventory)
        assert refused.status_code == 403, refused.text

    # Nothing written: the location, its routing and the profile are as before.
    location = db_session.get(Location, uuid.UUID(seat["id"]))
    db_session.refresh(location)
    assert location.lead_email is None and location.version == seat["version"]
    after = _profile(client, dealership_id)
    assert after["version"] == profile_before["version"]
    assert after["leadRouting"][0]["leadPhone"] is None
    assert not db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "location", AuditEvent.entity_id == location.id, AuditEvent.action == "update")
    ).all()


def test_the_manager_changes_the_lead_email_on_both_screens(client, db_session):
    dealership_id = _create_dealership(client)["id"]
    seat = _seat(client, dealership_id)
    manager = _manager(dealership_id)

    on_publishing = _put_routing(client, dealership_id, seat["id"], {**_ROUTING, "leadEmail": "leads@garage-muster.ch"}, manager)
    assert on_publishing.status_code == 200, on_publishing.text
    assert on_publishing.json()["leadRouting"][0]["leadEmail"] == "leads@garage-muster.ch"

    location = _seat(client, dealership_id)
    on_locations = _patch_location(client, dealership_id, location, {"leadEmail": "anfragen@garage-muster.ch"}, manager)
    assert on_locations.status_code == 200, on_locations.text
    assert on_locations.json()["leadEmail"] == "anfragen@garage-muster.ch"


def test_the_inventory_role_cannot_change_it_on_the_locations_screen(client):
    dealership_id = _create_dealership(client)["id"]
    location = _seat(client, dealership_id)

    refused = _patch_location(client, dealership_id, location, {"leadEmail": "leads@garage-muster.ch"}, _role(dealership_id, AccessRole.INVENTORY))

    assert refused.status_code == 403
