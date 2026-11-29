"""Outbox worker entrypoint (PR-4, Decision 3) — `python -m app.worker`.
A separate background process from the web service: same codebase, same
database, different entrypoint. Provisioned as docker-compose's `worker`
service; on Render's staging it is declared in render.yaml but commented
out and not provisioned (KAN-234, ADR-081). Not a second deployable in
the ADR-015 sense — same code, same database, the bounded-context
boundary is unchanged; this is process topology, not architecture.

Polls every 1s, batch 100 (Decision 4). No LISTEN/NOTIFY — that trades a
poll-interval of latency we aren't paying for against a failure mode we
would be. No graceful-shutdown/signal handling: each poll cycle is one
Postgres transaction, so a bare kill mid-cycle just rolls that one cycle
back, which the at-least-once design already tolerates by construction —
deliberate, not an oversight.
"""

import logging
import os
import time

from sqlalchemy.orm import Session

from app.aftersales.consumers import BOOKING_PROJECTION_CONSUMERS as AFTERSALES_BOOKING_PROJECTION_CONSUMERS
from app.aftersales.consumers import CONTACT_MERGED_CONSUMER as AFTERSALES_CONTACT_MERGED_CONSUMER
from app.aftersales.consumers import VEHICLE_MERGED_CONSUMER as AFTERSALES_VEHICLE_MERGED_CONSUMER
from app.aftersales.consumers import handle_booking_fact_message as project_order_bookings
from app.aftersales.consumers import handle_contact_merged_message as move_workshop_orders_on_contact_merged
from app.aftersales.consumers import handle_vehicle_merged_message as move_workshop_orders_on_vehicle_merged
from app.aftersales.daily_jobs import (
    run_daily_booking_release_repair,
    run_daily_order_labels,
    run_daily_package_labels,
)
from app.aftersales.public import (
    oldest_order_label_age_seconds,
    oldest_package_label_age_seconds,
)
from app.contact.consumers import (
    handle_stock_item_booking_purchased_message,
    handle_stock_item_booking_storno_message,
    handle_vehicle_summary_changed_message,
)
from app.contact.consumers import handle_stock_item_purchased_message as handle_trade_in_purchased_message
from app.contact.consumers import handle_stock_item_storno_message as handle_trade_in_storno_message
from app.contact.public import (
    oldest_advisor_label_age_seconds,
    oldest_vehicle_party_label_age_seconds,
    refresh_advisor_labels,
    refresh_vehicle_party_labels,
)
from app.contact.services.vehicle_merge import handle_vehicle_merged_message
from app.core.daily_scheduler import register_daily_job, run_due_daily_jobs
from app.core.deployment_environment import require_valid_deployment_environment
from app.core.idempotent_route import run_daily_idempotency_record_purge
from app.core.observability import (
    configure_logging,
    configure_sentry,
    configure_tracing,
    record_consumer_lag_seconds,
    record_dead_letter_count,
    record_label_age_seconds,
    record_outbox_lag_seconds,
    record_reconciliation_age_seconds,
)
from app.core.outbox import consumer_lag_seconds, dead_letter_count, oldest_pending_age_seconds
from app.core.outbox_transport import InProcessTransport
from app.core.outbox_worker import poll_once
from app.core.reconciliation import seconds_since_last_reconciliation
from app.db import SessionLocal
from app.export_registry import register_exporters
from app.integration.consumers import (
    handle_business_profile_photos_message,
    handle_business_profile_push_message,
    handle_business_profile_push_on_dealership_message,
)
from app.integration.consumers import (
    handle_dealership_listings_withdrawn_message as disable_marketplace_connections_on_listings_withdrawn,
)
from app.integration.consumers import handle_dealership_offboarded_message as disable_connections_on_offboarded
from app.integration.daily_jobs import (
    run_daily_business_profile_drift_check,
    run_daily_business_profile_horizon_push,
    run_daily_business_profile_link_state_purge,
    run_daily_integration_jobs,
    run_daily_mail_link_state_purge,
)
from app.integration.public import (
    oldest_location_label_age_seconds,
    refresh_location_labels,
    register_mail_grant_revokers,
)
from app.inventory.consumers import (
    handle_contact_merged_message as move_stock_suppliers_on_contact_merged,
)
from app.inventory.consumers import (
    handle_dealership_offboarded_message as withdraw_listings_on_offboarded,
)
from app.inventory.consumers import (
    handle_sales_contract_cancelled_message,
    handle_sales_contract_confirmed_message,
    handle_sales_contract_fact_message,
    handle_stock_item_published_message,
    handle_stock_item_unpublished_message,
)
from app.inventory.consumers import (
    handle_vehicle_merged_message as move_stock_items_on_vehicle_merged,
)
from app.inventory.daily_jobs import run_daily_merged_record_repair, run_daily_reservation_sweep
from app.inventory.public import (
    SALES_CONTRACT_PROJECTION_CONSUMERS,
    oldest_configuration_label_age_seconds,
    oldest_stock_location_label_age_seconds,
    oldest_supplier_label_age_seconds,
    refresh_configuration_labels,
    refresh_stock_location_labels,
    refresh_supplier_labels,
)
from app.inventory.public import referenced_configuration_ids as referenced_by_stock_items
from app.labour_rate_agreement_merge import CONSUMER_NAME as AGREEMENTS_ON_CONTACT_MERGED
from app.labour_rate_agreement_merge import (
    move_labour_rate_agreements_on_contact_merged,
    refresh_agreement_contact_labels_daily,
)
from app.message_type_registry import register_message_types
from app.ownership_registry import register_ownership_providers
from app.planning.consumers import SAMPLE_NAMES_CONSUMER_NAME as PLANNING_SAMPLE_NAMES_CONSUMER
from app.planning.consumers import SAMPLE_NAMES_EVENT_TYPE as PLANNING_SAMPLE_NAMES_EVENT
from app.planning.consumers import STARTING_SETS_CONSUMER_NAME as PLANNING_STARTING_SETS_CONSUMER
from app.planning.consumers import STARTING_SETS_EVENT_TYPE as PLANNING_STARTING_SETS_EVENT
from app.planning.consumers import (
    handle_dealership_updated_message as rename_planner_samples_on_dealership_updated,
)
from app.planning.consumers import (
    handle_module_entitlement_granted_message as copy_starting_sets_on_module_granted,
)
from app.planning.public import oldest_location_label_age_seconds as oldest_planning_location_label_age_seconds
from app.planning.public import (
    oldest_person_label_age_seconds,
    refresh_person_labels,
)
from app.planning.public import refresh_location_labels as refresh_planning_location_labels
from app.platform.consumers import (
    handle_connected_account_revoked_message,
    handle_connection_expiry_approaching_message,
    handle_digest_released_message,
    handle_notification_delivered_message,
    handle_service_order_booking_release_decided_message,
    handle_service_order_job_stopped_message,
)
from app.platform.daily_jobs import (
    run_daily_notification_digest,
    run_daily_notification_purge,
    run_daily_revoked_grant_repair,
    run_daily_setup_checklist_regressions,
    run_daily_status_page_notifications,
    run_daily_support_session_expiry,
    run_daily_user_expiry,
)
from app.platform.public import oldest_agreement_contact_label_age_seconds
from app.reconciliation_runner import run_all_daily
from app.reporting.consumers import CONSUMER_NAME as REPORTING_PUBLIC_STOCK_CONSUMER
from app.reporting.consumers import EVENT_TYPE as REPORTING_WEBSITE_LISTING_EVENT
from app.reporting.consumers import handle_website_listing_changed_message
from app.sales.consumers import (
    handle_contact_merged_message,
    handle_stock_item_added_message,
    handle_stock_item_commercial_changed_message,
    handle_stock_item_purchased_message,
    handle_stock_item_reassigned_message,
    handle_stock_item_storno_message,
)
from app.sales.public import (
    oldest_contact_label_age_seconds,
    oldest_owner_label_age_seconds,
    refresh_contact_labels,
    refresh_owner_labels,
)
from app.sales.public import referenced_configuration_ids as referenced_by_offers_and_contracts
from app.setting_registry import register_settings
from app.status_registry import register_status_providers
from app.valuation.daily_jobs import run_daily_unused_provider_quote_purge
from app.valuation.public import referenced_configuration_ids as referenced_by_valuations
from app.vehicle.consumers import (
    handle_configuration_taken_message,
    handle_invoice_requested_message,
    handle_stay_arrived_message,
    handle_stock_holding_message,
)
from app.vehicle.daily_jobs import run_daily_unattached_configuration_purge
from app.vehicle.public import STOCK_HOLDING_CONSUMERS, run_daily_plate_lookup_purge

logger = logging.getLogger("app.worker")

_POLL_INTERVAL_SECONDS = 1.0
_HEARTBEAT_INTERVAL_SECONDS = 30.0


def configure_observability() -> None:
    """KAN-248 — the set-up app/main.py runs for the web process: JSON log
    lines, Sentry (an ERROR log line becomes an event, so the reconciliation
    alarm, a failing daily job and a failed reservation release reach
    someone) and the OTLP providers (so the heartbeat's alarm gauges are
    exported). Each is inert while its DMS_* variable is unset. Called at
    startup, not at import, so importing this module (the tests do) changes
    no process-wide state."""

    configure_logging()
    configure_sentry()
    # KAN-304: reported as its own service, never under the web's name.
    configure_tracing(process="worker")


def register_handlers(transport: InProcessTransport) -> None:
    """WP-7 PR-2 registered the first real consumer here: inventory turns
    `sales.contract.confirmed` (emitted by app.sales.services.contract.
    confirm_contract) into pipeline stock items — and, since KAN-101, gives
    a trade-in's item its valuation pointer.
    """

    transport.register(
        "sales.contract.confirmed",
        consumer_name="inventory.sales_contract_confirmed",
        handler=handle_sales_contract_confirmed_message,
    )
    # KAN-158 — Stock releases what a cancelled contract still holds: the
    # reservation it made itself on a manual configuration's pipeline item.
    transport.register(
        "sales.contract.cancelled",
        consumer_name="inventory.sales_contract_cancelled",
        handler=handle_sales_contract_cancelled_message,
    )
    # KAN-630 — Stock's projection of Sales' contracts, which its orphan sweep
    # and «Einkauf stornieren» read instead of asking Sales (ADR-131).
    for event_type, consumer_name in SALES_CONTRACT_PROJECTION_CONSUMERS.items():
        transport.register(event_type, consumer_name=consumer_name, handler=handle_sales_contract_fact_message)
    # WP-8 PR-6 — the second real consumer: sales.stock_item_purchased
    # maintains its own local is_invoiceable replica (ADR-052).
    transport.register(
        "inventory.stock_item.purchased",
        consumer_name="sales.stock_item_purchased",
        handler=handle_stock_item_purchased_message,
    )
    # KAN-146 (ADR-052: storno "sets it back") — a stornoed purchase deletes
    # Sales' replica row, so every contract on the car derives «nicht
    # fakturierbar» until it is bought again.
    transport.register(
        "inventory.stock_item.storno",
        consumer_name="sales.stock_item_storno",
        handler=handle_stock_item_storno_message,
    )
    # KAN-553 (ADR-115) — Stock changed a car's commercial data: Sales
    # flags the open offers and pending contracts on it.
    transport.register(
        "inventory.stock_item.commercial_changed",
        consumer_name="sales.stock_item_commercial_changed",
        handler=handle_stock_item_commercial_changed_message,
    )
    # KAN-185 (ADR-047; Anto, 2026-10-31, option A) — a contact merge moves
    # Sales' records of the duplicate (offers, contracts, deals) to the
    # survivor in Sales' own transaction; the merge writes nothing of Sales'. A failure is redelivered on the outbox's
    # backoff and dead-lettered (with its alert) after the last attempt.
    transport.register(
        "contact.merged",
        consumer_name="sales.contact_merged",
        handler=handle_contact_merged_message,
    )
    # KAN-465 — the same fact moves the stock items whose supplier is the
    # duplicate contact to the survivor, with its name. KAN-464 PR-5 retired
    # the old-name twins (`sales.`/`inventory.customer_merged` on
    # `customer.merged`): no environment that runs a worker held one pending
    # or dead (staging runs none and held none, 2026-11-25).
    transport.register(
        "contact.merged",
        consumer_name="inventory.contact_merged",
        handler=move_stock_suppliers_on_contact_merged,
    )
    # KAN-837 — and the workshop orders naming the duplicate as customer, invoice
    # recipient or driver, in Aftersales' own transaction.
    transport.register(
        "contact.merged",
        consumer_name=AFTERSALES_CONTACT_MERGED_CONSUMER,
        handler=move_workshop_orders_on_contact_merged,
    )
    # KAN-812 (criterion 6) — Aftersales' projection of an order's planner bookings: «neu
    # einplanen», hours planned, the people, and the order's time following its slot moved on
    # the planner page (decision 12). Planning never calls Aftersales (ADR-211).
    for event_type, consumer_name in AFTERSALES_BOOKING_PROJECTION_CONSUMERS.items():
        transport.register(event_type, consumer_name=consumer_name, handler=project_order_bookings)
    # KAN-831 (ADR-232) — and the duplicate's labour-rate agreements, in platform's own
    # transaction, composed in app/labour_rate_agreement_merge.py (contact is above platform).
    transport.register(
        "contact.merged",
        consumer_name=AGREEMENTS_ON_CONTACT_MERGED,
        handler=move_labour_rate_agreements_on_contact_merged,
    )
    # KAN-632 (ADR-147) — the contact context's record of Stock's bookings,
    # which the two trade-in consumers below judge an event's order by. Its
    # own consumers, so a failing trade-in step never loses the row; and
    # registered first: the transport runs one event type's consumers in
    # registration order, each in its own committed transaction, so an
    # event's booking row is there before its own trade-in step runs.
    transport.register(
        "inventory.stock_item.purchased",
        consumer_name="contact.stock_item_bookings_on_purchased",
        handler=handle_stock_item_booking_purchased_message,
    )
    transport.register(
        "inventory.stock_item.storno",
        consumer_name="contact.stock_item_bookings_on_storno",
        handler=handle_stock_item_booking_storno_message,
    )
    # KAN-189 (Anto, 2026-11-02, option A) — a bought trade-in's contact is
    # recorded as the car's former owner and keeper, in the contact
    # context's own transaction.
    transport.register(
        "inventory.stock_item.purchased",
        consumer_name="contact.trade_in_purchased",
        handler=handle_trade_in_purchased_message,
    )
    # KAN-572 (Anto, 2026-11-07, option C) — a trade-in whose purchase was
    # stornoed and which went back to its contact reopens that contact as
    # owner and keeper, in the contact context's own transaction.
    transport.register(
        "inventory.stock_item.storno",
        consumer_name="contact.trade_in_storno",
        handler=handle_trade_in_storno_message,
    )
    # KAN-144 — a manual configuration's contract learns the pipeline stock
    # item its confirmation created, so the purchase gate can apply to it.
    transport.register(
        "inventory.stock_item.added",
        consumer_name="sales.stock_item_added",
        handler=handle_stock_item_added_message,
    )
    # KAN-513 — a second contract on the same configuration reuses the
    # ordered car while it is free on stock; Sales links it the same way.
    transport.register(
        "inventory.stock_item.reassigned",
        consumer_name="sales.stock_item_reassigned",
        handler=handle_stock_item_reassigned_message,
    )
    # KAN-27 (WP-7, ADR-062) — the first consumer to perform outbound I/O
    # to a third party. Both events funnel into the same full-feed
    # recompute (marketplace_transmission.assemble_and_transmit) — see
    # app.inventory.consumers's own docstring for why unpublish needs a
    # consumer at all when it emits the "same" minimal payload as publish.
    transport.register(
        "inventory.stock_item.published",
        consumer_name="inventory.marketplace_transmission_on_publish",
        handler=handle_stock_item_published_message,
    )
    transport.register(
        "inventory.stock_item.unpublished",
        consumer_name="inventory.marketplace_transmission_on_unpublish",
        handler=handle_stock_item_unpublished_message,
    )
    # KAN-523 — the plate a sold car leaves with, entered at «Rechnung
    # anfordern», is recorded on its vehicle-mdm record in the group register.
    transport.register(
        "sales.contract.invoice_requested",
        consumer_name="vehicle.plate_on_invoice_requested",
        handler=handle_invoice_requested_message,
    )
    # KAN-813 (check 24) — the mileage of «Fahrzeug ist da» becomes the car's odometer
    # reading with the source «service visit».
    transport.register(
        "aftersales.service_stay.arrived",
        consumer_name="vehicle.odometer_from_service_visit",
        handler=handle_stay_arrived_message,
    )
    # KAN-186 — a vehicle's changed label (a VIN correction, a new first
    # registration) reaches every party row naming it when the event is
    # delivered; the nightly contact.vehicle_party_labels stays the backstop.
    transport.register(
        "vehicle.vehicle_mdm.summary_changed",
        consumer_name="contact.vehicle_party_labels_on_summary_changed",
        handler=handle_vehicle_summary_changed_message,
    )
    # KAN-634 (ADR-131) — a vehicle merge (FR-V-12) moves contact's party
    # rows from the duplicate onto the survivor when the fact is delivered;
    # vehicle publishes it and never calls contact.
    transport.register(
        "vehicle.vehicle_mdm.merged",
        consumer_name="contact.vehicle_parties_on_vehicle_merged",
        handler=handle_vehicle_merged_message,
    )
    # KAN-524 (Anto, Q2 A, Q3 A) — the same fact moves Stock's items onto the
    # survivor, a car in stock taking its VIN (and its configuration's).
    transport.register(
        "vehicle.vehicle_mdm.merged",
        consumer_name="inventory.stock_items_on_vehicle_merged",
        handler=move_stock_items_on_vehicle_merged,
    )
    # KAN-837 — the workshop orders naming the merged record follow it.
    transport.register(
        "vehicle.vehicle_mdm.merged",
        consumer_name=AFTERSALES_VEHICLE_MERGED_CONSUMER,
        handler=move_workshop_orders_on_vehicle_merged,
    )
    # KAN-270 — a host took a configuration: vehicle stamps it taken, so the
    # daily purge of configurations no host ever took keeps it for good.
    for event_type, consumer_name in (
        ("sales.offer.configuration_attached", "vehicle.configuration_taken_by_offer"),
        ("sales.contract.configuration_attached", "vehicle.configuration_taken_by_contract"),
        ("inventory.stock_item.added", "vehicle.configuration_taken_by_added_stock_item"),
        ("inventory.stock_item.configuration_attached", "vehicle.configuration_taken_by_stock_item"),
        ("valuation.created", "vehicle.configuration_taken_by_valuation"),
    ):
        transport.register(event_type, consumer_name=consumer_name, handler=handle_configuration_taken_message)
    # KAN-667 (ADR-131) — Vehicle's projection of the records a Betrieb holds
    # in stock, fed by Stock's own facts (the item got its record; the item
    # left stock): the identity PATCH refuses a VIN change on such a car
    # without asking Stock, and the Vehicle 360 links to «VIN korrigieren».
    for event_type, consumer_name in STOCK_HOLDING_CONSUMERS.items():
        transport.register(event_type, consumer_name=consumer_name, handler=handle_stock_holding_message)
    # KAN-216 (D-A-40, FR-A-49/50) — Web Push is a pointer to the inbox: the
    # title and link of a delivered notification, and one pointer per digest.
    transport.register(
        "platform.notification.delivered",
        consumer_name="platform.web_push_on_notification",
        handler=handle_notification_delivered_message,
    )
    transport.register(
        "platform.notification_digest.released",
        consumer_name="platform.web_push_on_digest",
        handler=handle_digest_released_message,
    )
    # KAN-412 (FR-AU-24) — a revoked connected account is ended at the
    # provider by its registered revoker; a refusal is retried, then
    # dead-letters.
    transport.register(
        "platform.connected_account.revoked",
        consumer_name="platform.connected_account_provider_revocation",
        handler=handle_connected_account_revoked_message,
    )
    # KAN-218's `platform.data_export.requested` has no consumer here: since
    # KAN-738 the web service produces the export, because the object store
    # is the web's disk (app/platform/administration/services/data_export_runner.py).
    # KAN-222 (FR-A-22): integration's fact that a connection nears its
    # expiry becomes its Betrieb's managers' `administration` notification —
    # platform raises it on its own session; integration never calls notify
    # (ADR-047).
    transport.register(
        "integration.connection.expiry_approaching",
        consumer_name="platform.administration_notification_on_connection_expiry",
        handler=handle_connection_expiry_approaching_message,
    )
    # KAN-861 (ruling 48, ADR-172): Aftersales' fact that a job with running
    # clocks was stopped becomes each clocked person's `assignment`
    # notification — platform raises it on its own session; Aftersales never
    # calls notify (ADR-047).
    transport.register(
        "aftersales.service_order_job.stopped",
        consumer_name="platform.assignment_notification_on_workshop_job_stopped",
        handler=handle_service_order_job_stopped_message,
    )
    # KAN-866 (ADR-172): released bookings become the order's advisor's notification.
    transport.register("aftersales.service_order_booking_release.decided", handler=handle_service_order_booking_release_decided_message,
                       consumer_name="platform.assignment_notification_on_bookings_released")
    # KAN-218 (Anto, 2026-11-14, Q3 A): an offboarded Betrieb's live listings
    # are withdrawn and its connections disabled, each context on its own
    # session (ADR-131, rule 12). Facts, not registration order (delivery is
    # per consumer and unordered): Integration disables the connections Stock
    # publishes through only on Stock's fact that it has withdrawn through them.
    transport.register(
        "platform.dealership.offboarded",
        consumer_name="inventory.listings_withdrawn_on_offboarded",
        handler=withdraw_listings_on_offboarded,
    )
    transport.register(
        "platform.dealership.offboarded",
        consumer_name="integration.connections_disabled_on_offboarded",
        handler=disable_connections_on_offboarded,
    )
    transport.register(
        "inventory.dealership_listings.withdrawn",
        consumer_name="integration.marketplace_connections_disabled_on_withdrawn",
        handler=disable_marketplace_connections_on_listings_withdrawn,
    )
    # KAN-226 PR-3 — Google Business Profile, Nexotec → Google: Platform's
    # location facts (and Integration's own fact that a binding went live)
    # push the location's fields (photos: KAN-784 below). Each reads the
    # current state through platform.public; a refusal of the grant moves the
    # binding to error, anything else is retried, then dead-letters.
    for event_type, consumer_name in (
        ("platform.location.updated", "integration.business_profile_push_on_location_updated"),
        ("platform.location.schedule_changed", "integration.business_profile_push_on_schedule_changed"),
        ("integration.gbp_location_binding.activated", "integration.business_profile_push_on_binding_activated"),
    ):
        transport.register(event_type, consumer_name=consumer_name, handler=handle_business_profile_push_message)
    # KAN-784 (ADR-209) — the location's photos: the worker cannot read the
    # object store's disk, so it only queues a photo pass; the web service's
    # gbp_photo_runner uploads.
    for event_type, consumer_name in (
        ("platform.publishing_profile.updated", "integration.business_profile_photos_on_profile_updated"),
        ("platform.location.updated", "integration.business_profile_photos_on_location_updated"),
        ("integration.gbp_location_binding.activated", "integration.business_profile_photos_on_binding_activated"),
    ):
        transport.register(event_type, consumer_name=consumer_name, handler=handle_business_profile_photos_message)
    # KAN-785 — the Betrieb's website is one of the pushed fields: its own
    # fact pushes every bound location of that Betrieb.
    transport.register(
        "platform.dealership.updated",
        consumer_name="integration.business_profile_push_on_dealership_updated",
        handler=handle_business_profile_push_on_dealership_message,
    )
    # KAN-225 — the public stock projection the Betrieb's website reads
    # (FR-A-27), built from Stock's statements only.
    transport.register(
        REPORTING_WEBSITE_LISTING_EVENT,
        consumer_name=REPORTING_PUBLIC_STOCK_CONSUMER,
        handler=handle_website_listing_changed_message,
    )
    # KAN-808 PR-1d (ADR-222) — a Betrieb that first holds Aftersales gets
    # Nexotec's planner starting sets, once ever (planning's marker row).
    transport.register(
        PLANNING_STARTING_SETS_EVENT,
        consumer_name=PLANNING_STARTING_SETS_CONSUMER,
        handler=copy_starting_sets_on_module_granted,
    )
    # KAN-841 — the Betrieb's correspondence language changed: its planner
    # entries that are still samples take that language's name.
    transport.register(
        PLANNING_SAMPLE_NAMES_EVENT,
        consumer_name=PLANNING_SAMPLE_NAMES_CONSUMER,
        handler=rename_planner_samples_on_dealership_updated,
    )

    if os.environ.get("DMS_OUTBOX_WORKER_CI_SMOKE_TEST_PROBE") == "1":
        _register_ci_smoke_test_probe(transport)


def _register_ci_smoke_test_probe(transport: InProcessTransport) -> None:
    """CI-only, gated behind DMS_OUTBOX_WORKER_CI_SMOKE_TEST_PROBE=1 — never
    set in a real deployment. Lets the CI job that runs this actual
    process (not poll_once() called directly from pytest) have something
    to dispatch, proving the real entrypoint end to end. The handler does
    nothing beyond succeeding: outbox_message.status and processed_event
    are both real production tables, so no domain-side-effect table is
    needed for this specific proof — that coverage already lives in
    tests/core/test_outbox.py, which uses tests/demo_models.py's DemoWidget.
    """

    def _probe_handler(db, message):
        pass

    transport.register("test.probe.ci_smoke_test", consumer_name="ci.smoke_test_probe", handler=_probe_handler)


def _heartbeat(db, transport: InProcessTransport) -> None:
    lag = oldest_pending_age_seconds(db)
    dead = dead_letter_count(db)
    record_outbox_lag_seconds(lag)
    record_dead_letter_count(dead)

    consumer_lags: dict[str, float | None] = {}
    for consumer_name in sorted(transport.registered_consumer_names()):
        consumer_lag = consumer_lag_seconds(db, consumer_name=consumer_name)
        consumer_lags[consumer_name] = consumer_lag
        record_consumer_lag_seconds(consumer_name, consumer_lag)

    reconciliation_age = seconds_since_last_reconciliation(db)
    record_reconciliation_age_seconds(reconciliation_age)

    vehicle_party_label_age = oldest_vehicle_party_label_age_seconds(db)
    record_label_age_seconds("vehicle_party.vehicle", vehicle_party_label_age)
    advisor_label_age = oldest_advisor_label_age_seconds(db)
    record_label_age_seconds("contact.advisor", advisor_label_age)
    owner_label_age = oldest_owner_label_age_seconds(db)
    record_label_age_seconds("sales.owner", owner_label_age)
    contact_label_age = oldest_contact_label_age_seconds(db)
    record_label_age_seconds("sales.contact", contact_label_age)
    configuration_label_age = oldest_configuration_label_age_seconds(db)
    record_label_age_seconds("inventory.configuration", configuration_label_age)
    stock_location_label_age = oldest_stock_location_label_age_seconds(db)
    record_label_age_seconds("inventory.location", stock_location_label_age)
    supplier_label_age = oldest_supplier_label_age_seconds(db)
    record_label_age_seconds("inventory.supplier", supplier_label_age)
    location_label_age = oldest_location_label_age_seconds(db)
    record_label_age_seconds("integration.location", location_label_age)
    planning_person_label_age = oldest_person_label_age_seconds(db)
    record_label_age_seconds("planning.person", planning_person_label_age)
    planning_location_label_age = oldest_planning_location_label_age_seconds(db)
    record_label_age_seconds("planning.location", planning_location_label_age)
    order_label_age = oldest_order_label_age_seconds(db)
    record_label_age_seconds("aftersales.order", order_label_age)
    package_label_age = oldest_package_label_age_seconds(db)
    record_label_age_seconds("aftersales.package", package_label_age)
    agreement_label_age = oldest_agreement_contact_label_age_seconds(db)
    record_label_age_seconds("platform.labour_rate_agreement", agreement_label_age)

    logger.info(
        "outbox heartbeat",
        extra={
            "oldestPendingAgeSeconds": lag,
            "deadLetterCount": dead,
            "consumerLagSeconds": consumer_lags,
            "reconciliationAgeSeconds": reconciliation_age,
            "vehiclePartyLabelAgeSeconds": vehicle_party_label_age,
            "advisorLabelAgeSeconds": advisor_label_age,
            "ownerLabelAgeSeconds": owner_label_age,
            "salesContactLabelAgeSeconds": contact_label_age,
            "configurationLabelAgeSeconds": configuration_label_age,
            "connectionLocationLabelAgeSeconds": location_label_age,
            "planningPersonLabelAgeSeconds": planning_person_label_age,
            "planningLocationLabelAgeSeconds": planning_location_label_age,
            "workshopOrderLabelAgeSeconds": order_label_age,
            "servicePackageLabelAgeSeconds": package_label_age,
            "labourRateAgreementLabelAgeSeconds": agreement_label_age,
        },
    )


# KAN-633 (ADR-131): every context whose rows store a configuration id, handed
# to vehicle's purge — vehicle sits below them and names none. A new host
# (aftersales, parts) adds its `referenced_configuration_ids` here, its
# `configuration_attached` fact, and the reconciliation check that its rows
# name no configuration vehicle has not stamped as taken.
CONFIGURATION_HOSTS = (
    referenced_by_offers_and_contracts,
    referenced_by_stock_items,
    referenced_by_valuations,
)


def _purge_unattached_configurations(db: Session) -> None:
    run_daily_unattached_configuration_purge(db, held_by_hosts=CONFIGURATION_HOSTS)


def _refresh_vehicle_party_labels(db: Session) -> None:
    changed = refresh_vehicle_party_labels(db)
    logger.info("contact.vehicle_party_labels: %d party row(s) relabelled", changed)


def _refresh_advisor_labels(db: Session) -> None:
    changed = refresh_advisor_labels(db)
    logger.info("contact.advisor_labels: %d contact(s) relabelled", changed)


def _refresh_owner_labels(db: Session) -> None:
    changed = refresh_owner_labels(db)
    logger.info("sales.owner_labels: %d offer, contract or deal row(s) relabelled", changed)


def _refresh_contact_labels(db: Session) -> None:
    changed = refresh_contact_labels(db)
    logger.info("sales.contact_labels: %d offer, contract or deal row(s) relabelled", changed)


def _refresh_configuration_labels(db: Session) -> None:
    changed = refresh_configuration_labels(db)
    logger.info("inventory.configuration_labels: %d stock item(s) relabelled", changed)


def _refresh_stock_location_labels(db: Session) -> None:
    report = refresh_stock_location_labels(db)
    logger.info(
        "inventory.location_labels: %d stock item(s) relabelled, %d left alone (no location of the item's business)",
        len(report.changed),
        len(report.unresolved),
    )


def _refresh_supplier_labels(db: Session) -> None:
    report = refresh_supplier_labels(db)
    logger.info(
        "inventory.supplier_labels: %d stock item(s) relabelled, %d left alone (no contact, or a merged one)",
        len(report.changed),
        len(report.unresolved),
    )


def _refresh_location_labels(db: Session) -> None:
    changed = refresh_location_labels(db)
    logger.info("integration.location_labels: %d connection(s) relabelled", changed)


def _refresh_planning_person_labels(db: Session) -> None:
    report = refresh_person_labels(db)
    logger.info(
        "planning.person_labels: %d planner resource(s) relabelled, %d left alone (no such user)",
        len(report.changed),
        len(report.unresolved),
    )


def _refresh_planning_location_labels(db: Session) -> None:
    report = refresh_planning_location_labels(db)
    logger.info(
        "planning.location_labels: %d planner resource(s) relabelled, %d left alone "
        "(no location of the resource's business)",
        len(report.changed),
        len(report.unresolved),
    )


def register_exports() -> None:
    """KAN-218: the export job asks every context's exporter through the
    registry, which the composition root fills."""

    register_exporters()


def register_ownership() -> None:
    """KAN-200: the expiry job hands a leaver's records over through the
    ownership registry, which the composition root fills."""

    register_ownership_providers()


def register_status() -> None:
    """KAN-223: the status page's notification job derives the page through
    the status registry, which the composition root fills."""

    register_status_providers()


def register_contact_message_types() -> None:
    """KAN-217: the send consumers and reminders to come read the message-type
    registry, which the composition root fills."""

    register_message_types()


def register_setting_declarations() -> None:
    """KAN-805: every area's setting declarations, for the worker's readers of
    the settings store (the setup checklist's daily job from KAN-805 PR-3)."""

    register_settings()


def register_daily_jobs() -> None:
    """Twenty daily jobs, run in registration order once per day on this
    process (app.core.daily_scheduler):

    1. ``integration.daily_jobs`` — ADR-025's expiry warnings, ADR-024's
       retention purge and the support digest (PR-6). One composition root
       (app/integration/daily_jobs.py), one registration. It ran the
       catalogue delta sync too until no provider was asked for its whole
       catalogue any more (2026-10-29, KAN-485).
    2. ``contact.vehicle_party_labels`` — KAN-84: re-reads every
       VehicleParty's denormalised vehicle label (VIN, number, make, model,
       year, trim) through app.vehicle.public, so a catalogue match or VIN
       correction made after the link shows within a day.
    3. ``contact.advisor_labels`` — KAN-403: re-reads the name of every
       contact's advisor through app.platform.public, so a renamed user's
       new name reaches the contact cards within a day. A deactivated
       user's label is kept as it was.
    4. ``sales.owner_labels`` — KAN-404: the same for the responsible
       seller's name on every offer, contract and deal row (KAN-200's
       ``owner_label``), so a renamed seller's new name reaches the Sales grid
       within a day.
    5. ``sales.contact_labels`` — KAN-590: the same for the contact's
       name (and correspondence language) on open work — an offer no
       signed contract was made from, a pending contract and their deal
       rows — through
       app.contact.public, so a corrected name reaches the Sales list and the
       next document within a day. A signed contract keeps the name the buyer
       signed under (Anto, 2026-11-10).
    6. ``inventory.configuration_labels`` — KAN-534: the same for Stock's
       copy of each stock item's configuration label, so a configuration
       edited after it was attached («Konfiguration bearbeiten», KAN-510)
       shows its new label in the stock list's «Konfiguration» column within
       a day. The item's own ``vehicle_label`` («Fahrzeug») is not touched.
    6b. ``inventory.location_labels`` — KAN-739: the same for Stock's copy
       of each stock item's location name, through app.platform.public, so a
       renamed site shows in the stock list's «Standort» column within a day.
    6c. ``inventory.supplier_labels`` — KAN-465: the same for Stock's copy
       of each booked item's supplier contact name, through
       app.contact.public, so a renamed contact shows in the stock list's
       «Lieferant» column within a day.
    7. ``integration.location_labels`` — KAN-222: the same for a
       connection's copy of the name of the location it is bound to
       (FR-A-21), through app.platform.public, so a renamed site shows on
       the integration cards within a day.
    7b. ``planning.person_labels`` — KAN-808 PR-1b (ADR-221): the same for
       a person resource's copy of its user's name, through
       app.platform.public, so a renamed colleague shows in the planner
       within a day. A deactivated user's label is kept as it was.
    7c. ``planning.location_labels`` — KAN-808 PR-1b: the same for every
       planner resource's copy of its location's name.
    7d. ``aftersales.order_labels`` — KAN-837: a workshop order's copies of
       its three contacts', its car's and its location's names, through
       each owner's public, and (KAN-845) its labour positions' category
       names — an open order's follow, a frozen order's are kept.
    7e. ``aftersales.package_labels`` — KAN-818: a service-catalogue
       position's copy of its labour category's name, through platform's
       public.
    7f. ``platform.labour_rate_agreement_labels`` — KAN-831: a labour-rate
       agreement's copy of its contact's name, read through app.contact.public
       in app/labour_rate_agreement_merge.py. A merged contact's row is left
       alone (the merge consumer moves it).
    8. ``reconciliation.run_all`` — the nightly cross-context reconciliation
       (P-10, CLAUDE.md rule 10). There are no cross-context foreign keys
       anywhere in this codebase, so the database cannot detect a dangling
       reference; this job walking every context's ReferenceCheck list is
       the entire compensating control. A finding is logged and swallowed (see
       app.reconciliation_runner.run_all_daily), never re-run the same day.
    9. ``inventory.orphaned_reservations.release`` — KAN-122: Stock frees a
       car whose reservation no longer has a signed contract behind it
       (app.inventory.daily_jobs). A repair, so not part of the read-only
       reconciliation; after it, so that, when reconciliation ran first that
       day, a reservation naming a missing contract is recorded as a
       dangling reference before it is released.
    9b. ``inventory.merged_record_items.repair`` — KAN-724: a stock item the
       consumer of ``vehicle.vehicle_mdm.merged`` had to leave on the merged
       record (its Betrieb held the survivor live under a chassis number,
       KAN-535) is moved onto the live record once nothing blocks it, with the
       consumer's audit row and VIN take-over. A repair, so after
       reconciliation: the night's report names the item first.
    9c. ``aftersales.booking_releases`` — KAN-812: a release in the planner a
       workshop order decided (a job declined, deleted or stopped, the order
       cancelled, a no-show) that did not go through after the order's
       commit is carried out, each on a session of its own; the decision is
       the row `service_order_booking_release` (ADR-047 addendum).
    10. ``vehicle.plate_lookup_cache.purge`` — deletes plate-lookup cache rows
       past their 30-day TTL (KAN-42, FR-C-02; revDSG data minimisation).
    11. ``core.idempotency_records.purge`` — deletes the Idempotency-Key
       records of HTTP requests older than 24 hours (KAN-119): a retry comes
       within minutes, and a stored response can carry personal data. The
       records a context keeps under its own path (inventory's
       ``inventory.reserve:<item>``) are left alone.
    12. ``platform.user_expiry`` — KAN-200 (FR-A-12): a user whose
       ``valid_to`` has passed is deactivated and their open records released
       to the modules' queues; a release a module refused is retried for 30
       days (a repair of the owning step, after reconciliation like Stock's
       sweep, so the night's report still names the record first).
    13. ``platform.notifications.digest`` — KAN-216 (FR-A-48): notifications
       held for a family set to ``digest`` reach the inbox; one push each.
    14. ``platform.notifications.purge`` — KAN-216 (FR-A-50, FR-A-49): the
       inbox keeps 90 days; no push subscription outlives a revoked session.
    15. ``platform.connected_account.repair`` — KAN-559 (FR-AU-24, ADR-118):
       every revoked connected-account grant still holding a secret reference
       is ended at the provider again (an outage longer than the outbox's
       retries, a grant revoked before its revoker was registered). A repair,
       so after reconciliation: the night's report names the grant first.
    16. (none) — KAN-218's ``platform.data_exports.expire`` left the worker
       in KAN-738: an export's file is on the web service's disk, so the web
       deletes it seven days on (app/platform/administration/services/data_export_runner.py).
       No job deletes an offboarded Betrieb's archive (Anto, 2026-11-14):
       reconciliation reports one past its ten years; the deletion is manual.
    17. ``platform.setup_checklist.regressions`` — KAN-214 (D-A-21, FR-A-26):
       a setup-checklist item that broke after activation (an IBAN deleted,
       a location's hours removed) raises one ``administration``
       notification to the Betrieb's managers per regression; an item
       complete again closes it. Not a repair: the action the item blocks is
       refused meanwhile by the module that runs it.
    17a0. ``integration.business_profile.horizon_push`` — KAN-793: every
       active Google Business Profile binding is offered to the push with
       today's facts, so a closed day that entered the one-year horizon
       reaches Google though no location event fired; the push's debounce
       sends nothing when the facts are unchanged. Not a repair: it is the
       push following the calendar. Before 17a, so the drift check compares
       the full horizon.
    17a. ``integration.business_profile.drift_check`` — KAN-226 PR-4: each
       active Google Business Profile binding's location is read back from
       Google and compared field by field with what the push sends; the
       result is recorded per binding for the drift card and the status page
       (app.integration.daily_jobs). It reports, never repairs; before 17b so
       a drift found tonight is announced tonight.
    17b. ``platform.status_page.notifications`` — KAN-223 (D-A-38): an item
       of the Betrieb's status page that is no longer green raises one
       ``administration`` notification to its managers, nothing more until
       it is green again. Derived health is only read, never repaired.
    17d. ``integration.mail_link_states.purge`` — KAN-763: a mailbox link
       state (KAN-215) used or expired more than a day ago is deleted
       (app.integration.daily_jobs). Retention, not a repair.
    17e. ``integration.business_profile_link_states.purge`` — KAN-226: the
       same for a Google Business Profile link state. Retention, not a repair.
    18. ``valuation.provider_quotes.purge_unused`` — KAN-599 (Anto,
       2026-11-13, option A): a provider quote no valuation references is
       deleted ten years after it was fetched, with an audit row; one a
       valuation references stays as long as the valuation
       (app.valuation.daily_jobs). Retention, not a repair.
    19. ``vehicle.configurations.purge_unattached`` — KAN-270 (Anto,
       2026-11-03, option C): a configuration no host ever took is deleted
       30 days after it was created, with an audit row and
       ``vehicle.configuration.discarded``; one a host holds is stamped taken
       and kept for good (app.vehicle.daily_jobs; the hosts it asks are
       ``CONFIGURATION_HOSTS``, KAN-633). Retention, not a repair.
    """

    register_daily_job("integration.daily_jobs", run_daily_integration_jobs)
    register_daily_job("contact.vehicle_party_labels", _refresh_vehicle_party_labels)
    register_daily_job("contact.advisor_labels", _refresh_advisor_labels)
    register_daily_job("sales.owner_labels", _refresh_owner_labels)
    register_daily_job("sales.contact_labels", _refresh_contact_labels)
    register_daily_job("inventory.configuration_labels", _refresh_configuration_labels)
    register_daily_job("inventory.location_labels", _refresh_stock_location_labels)
    register_daily_job("inventory.supplier_labels", _refresh_supplier_labels)
    register_daily_job("integration.location_labels", _refresh_location_labels)
    register_daily_job("planning.person_labels", _refresh_planning_person_labels)
    register_daily_job("planning.location_labels", _refresh_planning_location_labels)
    register_daily_job("aftersales.order_labels", run_daily_order_labels)
    register_daily_job("aftersales.package_labels", run_daily_package_labels)
    register_daily_job("platform.labour_rate_agreement_labels", refresh_agreement_contact_labels_daily)
    register_daily_job("reconciliation.run_all", run_all_daily)
    register_daily_job("inventory.orphaned_reservations.release", run_daily_reservation_sweep)
    # 9b. KAN-724: a stock item a vehicle merge had to leave on the duplicate follows once nothing blocks it.
    register_daily_job("inventory.merged_record_items.repair", run_daily_merged_record_repair)
    # 9c. KAN-812: a release in the planner an order decided (decline, delete, cancel, no-show) and
    #    that did not go through is carried out (ADR-047 addendum).
    register_daily_job("aftersales.booking_releases", run_daily_booking_release_repair)
    register_daily_job("vehicle.plate_lookup_cache.purge", run_daily_plate_lookup_purge)
    register_daily_job("core.idempotency_records.purge", run_daily_idempotency_record_purge)
    # 12. KAN-200 (FR-A-12): a user whose `valid_to` has passed is deactivated
    #    and their open records released to the modules' queues.
    register_daily_job("platform.user_expiry", run_daily_user_expiry)
    # 13./14. KAN-216 (FR-A-48, FR-A-50): the day's digests reach the inbox
    #    with one push each; the inbox keeps 90 days.
    register_daily_job("platform.notifications.digest", run_daily_notification_digest)
    register_daily_job("platform.notifications.purge", run_daily_notification_purge)
    # 15. KAN-559: a revoked grant still holding a reference is ended at the provider.
    register_daily_job("platform.connected_account.repair", run_daily_revoked_grant_repair)
    # 16. (KAN-738) the export's expiry runs on the web service, beside its disk.
    # 17. KAN-214: one administration notification per checklist item broken after activation.
    register_daily_job("platform.setup_checklist.regressions", run_daily_setup_checklist_regressions)
    # 17a0. KAN-793: a closed day that entered the one-year horizon reaches Google with no location event.
    register_daily_job("integration.business_profile.horizon_push", run_daily_business_profile_horizon_push)
    # 17a. KAN-226 PR-4: every active Business Profile binding is read back and its drift recorded.
    register_daily_job("integration.business_profile.drift_check", run_daily_business_profile_drift_check)
    # 17b. KAN-223: one administration notification per status-page item that is no longer green.
    register_daily_job("platform.status_page.notifications", run_daily_status_page_notifications)
    # 17c. KAN-221: a support session nobody ended has its timeout written into the row.
    register_daily_job("platform.support_sessions.close_expired", run_daily_support_session_expiry)
    # 17d. KAN-763: a mailbox link state used or expired more than a day ago goes.
    register_daily_job("integration.mail_link_states.purge", run_daily_mail_link_state_purge)
    # 17e. KAN-226: a Business Profile link state used or expired more than a day ago goes.
    register_daily_job("integration.business_profile_link_states.purge", run_daily_business_profile_link_state_purge)
    # 18. KAN-599: a provider quote no valuation references goes ten years after it was fetched.
    register_daily_job("valuation.provider_quotes.purge_unused", run_daily_unused_provider_quote_purge)
    # 19. KAN-270 (registered last): a configuration no host ever took goes after 30 days.
    register_daily_job("vehicle.configurations.purge_unattached", _purge_unattached_configurations)


def run(*, max_iterations: int | None = None) -> None:
    transport = InProcessTransport(SessionLocal)
    register_handlers(transport)
    register_ownership()
    register_exports()
    register_status()
    register_contact_message_types()
    register_setting_declarations()
    register_daily_jobs()
    # KAN-215 (ADR-118): the mailbox providers' revokers end a revoked grant
    # at Google / drop its token; platform's consumer runs them, here only.
    register_mail_grant_revokers(SessionLocal)

    iterations = 0
    last_heartbeat = 0.0
    while max_iterations is None or iterations < max_iterations:
        db = SessionLocal()
        try:
            result = poll_once(db, transport)
        finally:
            db.close()

        daily_db = SessionLocal()
        try:
            ran = run_due_daily_jobs(daily_db)
        finally:
            daily_db.close()
        if ran:
            logger.info("daily jobs ran", extra={"jobs": ran})

        if result.claimed:
            logger.info(
                "outbox poll",
                extra={
                    "claimed": result.claimed,
                    "published": result.published,
                    "retried": result.retried,
                    "dead": result.dead,
                },
            )

        now = time.monotonic()
        if now - last_heartbeat >= _HEARTBEAT_INTERVAL_SECONDS:
            heartbeat_db = SessionLocal()
            try:
                _heartbeat(heartbeat_db, transport)
            finally:
                heartbeat_db.close()
            last_heartbeat = now

        iterations += 1
        if max_iterations is None or iterations < max_iterations:
            time.sleep(_POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    configure_observability()
    # KAN-499, as app/main.py; after observability, so a refused start is reported.
    require_valid_deployment_environment()
    _max_iterations_env = os.environ.get("DMS_OUTBOX_WORKER_MAX_ITERATIONS")
    _max_iterations = int(_max_iterations_env) if _max_iterations_env else None
    logger.info("outbox worker starting", extra={"maxIterations": _max_iterations})
    run(max_iterations=_max_iterations)
