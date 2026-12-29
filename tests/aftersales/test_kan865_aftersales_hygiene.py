"""KAN-865 — aftersales hygiene after KAN-812.

1. `aftersales.public` no longer exports the two label refreshes: the daily
   jobs reach them through `app/aftersales/daily_jobs.py`, and nothing outside
   aftersales calls them.
2. The row menu's «Nicht erschienen» reason is an enum in the API schema
   (`NoShowMenuRefusal`): `NoShowRefusal`'s four values plus
   `service_order_frozen`, on the order summary and on the planning read.
3. `app/worker.py` has room under the file-size ratchet: the daily jobs'
   registration moved to the composition root `app/daily_job_registry.py`
   with the same jobs, in the same order.
"""

from app import daily_job_registry, worker
from app.aftersales import public as aftersales_public
from app.aftersales.models.order_planning import NoShowMenuRefusal, NoShowRefusal
from app.core import daily_scheduler
from tests.architecture.test_source_file_size_ratchet import LIMIT

# The daily jobs as app/worker.py registered them before KAN-865 (main @ 1bae51e), in order.
_JOBS_BEFORE_THE_MOVE = [
    "integration.daily_jobs",
    "contact.vehicle_party_labels",
    "contact.advisor_labels",
    "sales.owner_labels",
    "sales.contact_labels",
    "inventory.configuration_labels",
    "inventory.location_labels",
    "inventory.supplier_labels",
    "integration.location_labels",
    "integration.dealership_labels",  # KAN-1239
    "planning.person_labels",
    "planning.location_labels",
    "aftersales.order_labels",
    "aftersales.package_labels",
    "aftersales.due_date_labels",  # KAN-1529
    "platform.labour_rate_agreement_labels",
    "parts.supplier_labels",
    "parts.location_labels",
    "valuation.configuration_labels",
    "worktime.person_labels",
    "worktime.break_locations",
    "reconciliation.run_all",
    "inventory.orphaned_reservations.release",
    "inventory.merged_record_items.repair",
    "aftersales.booking_releases",
    "aftersales.work_follows",
    "aftersales.work_ends",
    "planning.merged_record_bookings.repair",  # KAN-1036
    "vehicle.group_vehicles.fill",  # KAN-1339
    "inventory.ageing_alerts",  # KAN-926
    "vehicle.plate_lookup_cache.purge",
    "core.idempotency_records.purge",
    "platform.user_expiry",
    "platform.notifications.digest",
    "platform.notifications.purge",
    "platform.connected_account.repair",
    "platform.setup_checklist.regressions",
    "integration.business_profile.horizon_push",
    "integration.business_profile.drift_check",
    "platform.status_page.notifications",
    "platform.support_sessions.close_expired",
    "integration.mail_link_states.purge",
    "integration.business_profile_link_states.purge",
    "sales.drafts.purge_untouched",  # KAN-1695
    "valuation.provider_quotes.purge_unused",
    "vehicle.configurations.purge_unattached",
]


def test_the_public_door_no_longer_hands_out_the_label_refreshes():
    exported = set(aftersales_public.__all__)
    assert "refresh_order_labels" not in exported
    assert "refresh_package_labels" not in exported
    assert not hasattr(aftersales_public, "refresh_order_labels")
    assert not hasattr(aftersales_public, "refresh_package_labels")


def test_the_menu_refusal_is_the_four_no_show_reasons_and_the_frozen_order():
    assert {member.value for member in NoShowMenuRefusal} == {member.value for member in NoShowRefusal} | {
        "service_order_frozen"
    }


def test_the_api_schema_types_the_no_show_refusal_as_that_enum(client):
    schemas = client.app.openapi()["components"]["schemas"]
    assert set(schemas["NoShowMenuRefusal"]["enum"]) == {member.value for member in NoShowMenuRefusal}
    for read in ("ServiceOrderSummary", "OrderPlanningRead"):
        field = schemas[read]["properties"]["noShowRefusal"]
        refs = [option.get("$ref") for option in field.get("anyOf", [field])]
        assert "#/components/schemas/NoShowMenuRefusal" in refs, f"{read}.noShowRefusal is {field}"


def test_the_daily_jobs_are_registered_as_before_from_their_own_composition_root(monkeypatch):
    monkeypatch.setattr(daily_scheduler, "_REGISTRY", {})
    assert worker.register_daily_jobs is daily_job_registry.register_daily_jobs
    worker.register_daily_jobs()
    assert list(daily_scheduler._REGISTRY) == _JOBS_BEFORE_THE_MOVE


def test_the_worker_has_room_under_the_ratchet():
    with open(worker.__file__, encoding="utf-8") as source:
        lines = len(source.read().splitlines())
    assert lines <= LIMIT - 200, f"app/worker.py is at {lines} of {LIMIT} lines"
