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

`--drain` delivers what is due once and exits (KAN-952, app/outbox_drain.py).
"""

import logging
import os
import sys
import time

from app.aftersales.consumers import BOOKING_PROJECTION_CONSUMERS as AFTERSALES_BOOKING_PROJECTION_CONSUMERS
from app.aftersales.consumers import CONTACT_MERGED_CONSUMER as AFTERSALES_CONTACT_MERGED_CONSUMER
from app.aftersales.consumers import VEHICLE_MERGED_CONSUMER as AFTERSALES_VEHICLE_MERGED_CONSUMER
from app.aftersales.consumers import handle_booking_fact_message as project_order_bookings
from app.aftersales.consumers import handle_contact_merged_message as move_workshop_orders_on_contact_merged
from app.aftersales.consumers import handle_vehicle_merged_message as move_workshop_orders_on_vehicle_merged
from app.aftersales.public import (
    SERVICE_ORDER_CONFIGURATION_ATTACHED_EVENT,
    SERVICE_ORDER_VEHICLE_IDENTIFIED_EVENT,
    SERVICE_STAY_VEHICLE_IDENTIFIED_EVENT,
    oldest_order_label_age_seconds,
    oldest_package_label_age_seconds,
)
from app.checklist_registry import register_checklist_contributions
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
)
from app.contact.services.vehicle_merge import handle_vehicle_merged_message
from app.core.daily_scheduler import run_due_daily_jobs
from app.core.deployment_environment import require_valid_deployment_environment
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
from app.daily_job_registry import register_daily_jobs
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
from app.integration.public import (
    oldest_location_label_age_seconds,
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
    handle_stock_item_commercial_changed_for_feed_message,
    handle_stock_item_listing_changed_message,
    handle_stock_item_published_message,
    handle_stock_item_unpublished_message,
    send_due_marketplace_feeds,
)
from app.inventory.consumers import (
    handle_vehicle_merged_message as move_stock_items_on_vehicle_merged,
)
from app.inventory.public import (
    SALES_CONTRACT_PROJECTION_CONSUMERS,
    oldest_configuration_label_age_seconds,
    oldest_stock_location_label_age_seconds,
    oldest_supplier_label_age_seconds,
)
from app.labour_rate_agreement_merge import CONSUMER_NAME as AGREEMENTS_ON_CONTACT_MERGED
from app.labour_rate_agreement_merge import (
    move_labour_rate_agreements_on_contact_merged,
)
from app.message_type_registry import register_message_types
from app.ownership_registry import register_ownership_providers
from app.parts import consumers as parts_consumers
from app.parts import public as parts_public
from app.planning.consumers import ORDER_VEHICLE_IDENTIFIED_CONSUMER_NAME as PLANNING_ORDER_VEHICLE_IDENTIFIED_CONSUMER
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
from app.planning.consumers import (
    handle_order_vehicle_identified_message as move_bookings_on_order_vehicle_identified,
)
from app.planning.public import oldest_location_label_age_seconds as oldest_planning_location_label_age_seconds
from app.planning.public import (
    oldest_person_label_age_seconds,
)
from app.planning_vehicle_merge import CONSUMER_NAME as PLANNING_BOOKINGS_ON_VEHICLE_MERGED
from app.planning_vehicle_merge import move_planner_bookings_on_vehicle_merged
from app.platform.consumers import (
    handle_connected_account_revoked_message,
    handle_connection_expiry_approaching_message,
    handle_digest_released_message,
    handle_notification_delivered_message,
    handle_quality_check_failed_message,
    handle_service_order_booking_release_decided_message,
    handle_service_order_clock_added_message,
    handle_service_order_clock_corrected_message,
    handle_service_order_job_stopped_message,
    handle_service_order_position_done_message,
)
from app.platform.public import oldest_agreement_contact_label_age_seconds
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
)
from app.setting_registry import register_settings
from app.status_registry import register_status_providers
from app.valuation.consumers import CONTACT_MERGED_CONSUMER as VALUATION_CONTACT_MERGED_CONSUMER
from app.valuation.consumers import handle_contact_merged_message as move_valuations_on_contact_merged
from app.valuation.public import oldest_valuation_configuration_label_age_seconds
from app.vehicle.consumers import (
    handle_configuration_taken_message,
    handle_invoice_requested_message,
    handle_stay_arrived_message,
    handle_stay_departed_message,
    handle_stay_vehicle_identified_message,
    handle_stock_holding_message,
    handle_stock_purchase_message,
)
from app.vehicle.public import STOCK_HOLDING_CONSUMERS, STOCK_PURCHASE_CONSUMER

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
    # KAN-945 — and the valuations naming the duplicate, in valuation's own
    # transaction (a walk-in's valuation is the record most often made for a
    # freshly captured duplicate).
    transport.register(
        "contact.merged",
        consumer_name=VALUATION_CONTACT_MERGED_CONSUMER,
        handler=move_valuations_on_contact_merged,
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
    # KAN-957 — a published car's texts, photos or price changed: the same
    # full-feed recompute, skipped when a later delivery already held it.
    transport.register(
        "inventory.stock_item.listing_changed",
        consumer_name="inventory.marketplace_transmission_on_listing_changed",
        handler=handle_stock_item_listing_changed_message,
    )
    transport.register(
        "inventory.stock_item.commercial_changed",
        consumer_name="inventory.marketplace_transmission_on_commercial_changed",
        handler=handle_stock_item_commercial_changed_for_feed_message,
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
    # KAN-817 — the mileage of the handover reaches the car's record the same way.
    transport.register(
        "aftersales.service_stay.departed",
        consumer_name="vehicle.odometer_from_service_departure",
        handler=handle_stay_departed_message,
    )
    # KAN-862 (ADR-242 (4)) — a stay received before its VIN got the car's record: its arrival's
    # mileage (and a departure's) reaches the record, each with its own day.
    transport.register(
        SERVICE_STAY_VEHICLE_IDENTIFIED_EVENT,
        consumer_name="vehicle.odometer_on_vin_entered",
        handler=handle_stay_vehicle_identified_message,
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
        # KAN-862: a workshop order naming a car before its VIN.
        (SERVICE_ORDER_CONFIGURATION_ATTACHED_EVENT, "vehicle.configuration_taken_by_service_order"),
    ):
        transport.register(event_type, consumer_name=consumer_name, handler=handle_configuration_taken_message)
    # KAN-667 (ADR-131) — Vehicle's projection of the records a Betrieb holds
    # in stock, fed by Stock's own facts (the item got its record; the item
    # left stock): the identity PATCH refuses a VIN change on such a car
    # without asking Stock, and the Vehicle 360 links to «VIN korrigieren».
    for event_type, consumer_name in STOCK_HOLDING_CONSUMERS.items():
        transport.register(event_type, consumer_name=consumer_name, handler=handle_stock_holding_message)
    # KAN-949 — the bought car's record learns its make, model, first
    # registration, configuration and mileage from the same fact.
    transport.register(
        STOCK_PURCHASE_CONSUMER[0], consumer_name=STOCK_PURCHASE_CONSUMER[1], handler=handle_stock_purchase_message
    )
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
    # KAN-814 part 2a (decision 56, ADR-172): Aftersales' fact that a position was marked
    # done tells each colleague whose running clock it ended.
    transport.register(
        "aftersales.service_order_position.done",
        consumer_name="platform.assignment_notification_on_workshop_position_done",
        handler=handle_service_order_position_done_message,
    )
    # KAN-814 part 3b, KAN-1005 (decision 81, ruling 211; ADR-172): a clock somebody else corrected, or the desk
    # added, tells its person.
    for fact, handler in (("corrected", handle_service_order_clock_corrected_message),
                          ("added", handle_service_order_clock_added_message)):
        transport.register(f"aftersales.service_order_clock.{fact}", handler=handler,
                           consumer_name=f"platform.assignment_notification_on_workshop_clock_{fact}")
    # KAN-815 (decision 58, ADR-172): a failed quality check tells the people who clocked on the order.
    transport.register(
        "aftersales.service_order_quality_check.failed",
        consumer_name="platform.assignment_notification_on_quality_check_failed",
        handler=handle_quality_check_failed_message,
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
    # KAN-963 (rulings 196, 213, 219; ADR-258) — Aftersales, not «Parts», copies the units and groups once.
    transport.register(
        parts_consumers.STARTING_UNITS_EVENT_TYPE,
        consumer_name=parts_consumers.STARTING_UNITS_CONSUMER_NAME,
        handler=parts_consumers.handle_module_entitlement_granted_message,
    )
    # KAN-841 — the Betrieb's correspondence language changed: its planner
    # entries that are still samples take that language's name.
    transport.register(
        PLANNING_SAMPLE_NAMES_EVENT,
        consumer_name=PLANNING_SAMPLE_NAMES_CONSUMER,
        handler=rename_planner_samples_on_dealership_updated,
    )
    # KAN-963 (ruling 174; KAN-841's rule) — likewise Parts' units and groups still samples.
    transport.register(
        parts_consumers.SAMPLE_NAMES_EVENT_TYPE,
        consumer_name=parts_consumers.SAMPLE_NAMES_CONSUMER_NAME,
        handler=parts_consumers.handle_dealership_updated_message,
    )
    # KAN-963 (ADR-267) — a contact merge moves Parts' supplier rows naming the duplicate.
    transport.register(
        parts_consumers.CONTACT_MERGED_EVENT_TYPE,
        consumer_name=parts_consumers.CONTACT_MERGED_CONSUMER_NAME,
        handler=parts_consumers.handle_contact_merged_message,
    )
    # KAN-862 (ADR-242 T3) — the workshop order's car got its VIN: its bookings move from the
    # configuration to the record (planning names no context above it; the event is handed in here).
    transport.register(
        SERVICE_ORDER_VEHICLE_IDENTIFIED_EVENT,
        consumer_name=PLANNING_ORDER_VEHICLE_IDENTIFIED_CONSUMER,
        handler=move_bookings_on_order_vehicle_identified,
    )
    # KAN-939 — a vehicle merge moves the planner's bookings of the merged record to the record the
    # car lives on (composed in app/planning_vehicle_merge.py: vehicle is above planning).
    transport.register(
        "vehicle.vehicle_mdm.merged",
        consumer_name=PLANNING_BOOKINGS_ON_VEHICLE_MERGED,
        handler=move_planner_bookings_on_vehicle_merged,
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
    record_label_age_seconds("parts.supplier", parts_public.oldest_supplier_label_age_seconds(db))
    record_label_age_seconds("parts.location", parts_public.oldest_location_label_age_seconds(db))
    valuation_configuration_label_age = oldest_valuation_configuration_label_age_seconds(db)
    record_label_age_seconds("valuation.configuration", valuation_configuration_label_age)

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
            "valuationConfigurationLabelAgeSeconds": valuation_configuration_label_age,
        },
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


def register_process_registries() -> None:
    """What a process of its own fills before a consumer runs; the web app fills the same at start."""

    register_ownership()
    register_exports()
    register_status()
    register_contact_message_types()
    register_setting_declarations()
    # KAN-963 (ADR-266): the checklist items owned above platform, for the checklist's daily job.
    register_checklist_contributions()


def run(*, max_iterations: int | None = None) -> None:
    transport = InProcessTransport(SessionLocal)
    register_handlers(transport)
    register_process_registries()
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

        with SessionLocal() as daily_db:
            ran = run_due_daily_jobs(daily_db)
        if ran:
            logger.info("daily jobs ran", extra={"jobs": ran})
        send_due_marketplace_feeds(SessionLocal)  # KAN-1032 (ADR-307): feeds whose edits went quiet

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
    if sys.argv[1:] == ["--drain"]:
        # KAN-952: deliver what is due once and exit — staging's drain on demand.
        from app.outbox_drain import drain_command

        print(drain_command(SessionLocal))  # the command's answer, read by whoever ran it
        sys.exit(0)
    _max_iterations_env = os.environ.get("DMS_OUTBOX_WORKER_MAX_ITERATIONS")
    _max_iterations = int(_max_iterations_env) if _max_iterations_env else None
    logger.info("outbox worker starting", extra={"maxIterations": _max_iterations})
    run(max_iterations=_max_iterations)
