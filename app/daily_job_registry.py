"""The worker's daily jobs, named in one place (KAN-865) — a composition root,
as `app/setting_registry.py` names every area's settings: it hands each
context's daily job to `app.core.daily_scheduler`'s registry, in the order
`register_daily_jobs` documents, and `app/worker.py::run` calls it once at
start-up. It left `app/worker.py` along that seam so the worker's consumer
registrations keep room under the file-size ratchet; the jobs, their names,
their order and their log lines are unchanged (the log lines still go to the
`app.worker` logger they always went to).
"""

import logging

from sqlalchemy.orm import Session

from app.aftersales.daily_jobs import (
    run_daily_booking_release_repair,
    run_daily_due_date_labels,
    run_daily_order_labels,
    run_daily_package_labels,
    run_daily_work_end_repair,
    run_daily_work_follow_repair,
)
from app.configuration_host_registry import CONFIGURATION_HOSTS
from app.contact.public import (
    refresh_advisor_labels,
    refresh_vehicle_party_labels,
)
from app.core.daily_scheduler import register_daily_job
from app.core.idempotent_route import run_daily_idempotency_record_purge
from app.group_vehicle_fill import run_daily_group_vehicle_fill
from app.integration.daily_jobs import (
    run_daily_business_profile_drift_check,
    run_daily_business_profile_horizon_push,
    run_daily_business_profile_link_state_purge,
    run_daily_integration_jobs,
    run_daily_mail_link_state_purge,
)
from app.integration.public import (
    refresh_dealership_labels,
    refresh_location_labels,
)
from app.inventory.daily_jobs import (
    run_daily_ageing_alerts,
    run_daily_merged_record_repair,
    run_daily_reservation_sweep,
)
from app.inventory.public import (
    refresh_configuration_labels,
    refresh_stock_location_labels,
    refresh_supplier_labels,
)
from app.labour_rate_agreement_merge import (
    refresh_agreement_contact_labels_daily,
)
from app.parts.daily_jobs import run_daily_location_labels as run_daily_parts_location_labels
from app.parts.daily_jobs import run_daily_supplier_labels as run_daily_parts_supplier_labels
from app.planning.public import refresh_location_labels as refresh_planning_location_labels
from app.planning.public import (
    refresh_person_labels,
)
from app.planning_vehicle_merge import run_daily_merged_record_booking_repair
from app.platform.daily_jobs import (
    run_daily_notification_digest,
    run_daily_notification_purge,
    run_daily_revoked_grant_repair,
    run_daily_setup_checklist_regressions,
    run_daily_status_page_notifications,
    run_daily_support_session_expiry,
    run_daily_user_expiry,
)
from app.reconciliation_runner import run_all_daily
from app.sales.daily_jobs import run_daily_untouched_draft_purge
from app.sales.public import (
    refresh_contact_labels,
    refresh_owner_labels,
)
from app.valuation.daily_jobs import run_daily_configuration_labels as run_daily_valuation_configuration_labels
from app.valuation.daily_jobs import run_daily_unused_provider_quote_purge
from app.vehicle.daily_jobs import run_daily_unattached_configuration_purge
from app.vehicle.public import run_daily_plate_lookup_purge
from app.worktime import public as worktime_public

# The log lines of the wrappers below are the worker's, as before KAN-865.
logger = logging.getLogger("app.worker")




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
    logger.info("sales.contact_labels: %d offer, contract, deal or keeper row(s) relabelled", changed)


def _refresh_configuration_labels(db: Session) -> None:
    changed = refresh_configuration_labels(db)
    logger.info("inventory.configuration_labels: %d stock item(s) brought in line with their configuration", changed)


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
        "inventory.supplier_labels: %d supplier label(s) relabelled, %d left alone (no contact, or a merged one)",
        len(report.changed),
        len(report.unresolved),
    )


def _refresh_location_labels(db: Session) -> None:
    changed = refresh_location_labels(db)
    logger.info("integration.location_labels: %d connection(s) relabelled", changed)


def _refresh_dealership_labels(db: Session) -> None:
    changed = refresh_dealership_labels(db)
    logger.info("integration.dealership_labels: %d connection(s) relabelled", changed)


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


def _refresh_worktime_person_labels(db: Session) -> None:
    report = worktime_public.refresh_person_labels(db)
    logger.info(
        "worktime.person_labels: %d person(s) and absence(s) relabelled, %d left alone (no such user)",
        len(report.changed),
        len(report.unresolved),
    )


def _refresh_worktime_break_locations(db: Session) -> None:
    report = worktime_public.refresh_break_location_labels(db)
    logger.info(
        "worktime.break_locations: %d break(s) relabelled, %d left alone (no location of the break's business)",
        len(report.changed),
        len(report.unresolved),
    )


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
       signed under (Anto, 2026-11-10); the keeper beside it («Halter, falls
       abweichend», KAN-1378) follows its contact.
    6. ``inventory.configuration_labels`` — KAN-534: the same for Stock's
       copy of each stock item's configuration label, so a configuration
       edited after it was attached («Konfiguration bearbeiten», KAN-510)
       shows its new label in the stock list's «Konfiguration» column within
       a day. The item's name («Fahrzeug», ADR-117 (2)), colour and body
       (KAN-1310) follow it too.
    6b. ``inventory.location_labels`` — KAN-739: the same for Stock's copy
       of each stock item's location name, through app.platform.public, so a
       renamed site shows in the stock list's «Standort» column within a day.
    6c. ``inventory.supplier_labels`` — KAN-465: the same for Stock's copy
       of each booked item's supplier contact name, through
       app.contact.public, so a renamed contact shows in the stock list's
       «Lieferant» column within a day; and (KAN-1265 PR 9a-2) of an
       ordered car's «Bestellt bei».
    7. ``integration.location_labels`` — KAN-222: the same for a
       connection's copy of the name of the location it is bound to
       (FR-A-21), through app.platform.public, so a renamed site shows on
       the integration cards within a day.
    7a. ``integration.dealership_labels`` — KAN-1239: the same for a
       connection's copy of its Betrieb's legal name, through
       app.platform.public, so a renamed Betrieb sorts under its new name in
       the platform's connection grid within a day.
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
    7e'. ``aftersales.due_date_labels`` — KAN-1529: a due date's copy of its
       car's name (the plate first), through vehicle's public.
    7f. ``platform.labour_rate_agreement_labels`` — KAN-831: a labour-rate
       agreement's copy of its contact's name, read through app.contact.public
       in app/labour_rate_agreement_merge.py. A merged contact's row is left
       alone (the merge consumer moves it).
    7g. ``parts.supplier_labels`` — KAN-963 (ADR-267): a supplier row's copy
       of its contact's name, through app.contact.public, so a supplier
       renamed in Kontakte reads so in Parts within a day.
    7h. ``parts.location_labels`` — KAN-963 (ADR-267 (2)): a location row's
       copy of its location's name, through app.platform.public.
    7i. ``valuation.configuration_labels`` — KAN-1033: a valuation's copy of
       its configuration's label, read through app.vehicle.public in the
       valuation's own Betrieb (ADR-029). The appraised car's own columns
       (ADR-066) and Sales' frozen copies (ADR-041) are never touched.
    7j. ``worktime.person_labels`` — KAN-1872 (ADR-522): the copy of the
       user's name on a person whose working time is kept, through
       app.platform.public. A deactivated user's label is kept as it was.
    7k. ``worktime.break_locations`` — KAN-1872: the same for the location's
       name on a fixed break that holds at one location only.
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
    9d. ``aftersales.work_follows`` — KAN-814 part 2c: the planner's follow of
       a technician's first start of a job that day (decision 43) that did not
       go through after the clock's commit is carried out, each on a session
       of its own; the decision is the row `service_order_work_follow`.
    9e. ``aftersales.work_ends`` — KAN-814 part 2d: the planner's end of a
       job's work when its last labour position was done (decision 85) that
       did not go through is carried out; the row `service_order_work_end`.
    9f. ``planning.merged_record_bookings.repair`` — KAN-1036: a booking
       that still names a merged vehicle record (resolved just before the
       merge committed, written after ``planning.bookings_on_vehicle_merged``
       ran) is moved onto the record the car lives on now
       (app/planning_vehicle_merge.py). A repair, so after reconciliation.
    9g. ``vehicle.group_vehicles.fill`` — KAN-1339 (ADR-043 as amended): every car
       a stock item, a workshop order, a valuation, an offer, a contract, a
       contact's vehicle link or Vehicle's own rows name is in its dealer
       group's list «Fahrzeuge» (app/group_vehicle_fill.py). Its first run,
       on the first poll after the deploy, fills the list for the cars older
       than the consumers; after that it repairs a missed fact, so after
       reconciliation, whose report names the row first. Its last step works
       every row's list values out again (KAN-1112, ADR-474): a plate that
       started or ended today, a renamed make or model.
    9h. ``inventory.ageing_alerts`` — KAN-926 (FR-I-14): a car in stock, not
       reserved, that reached one of its Betrieb's ageing thresholds states it once
       (app.inventory.services.ageing_alert); platform's consumer tells the
       Betrieb's managers. Not a repair: after the label jobs, so the
       fact carries the car's name of tonight.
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
    17f. ``sales.drafts.purge_untouched`` — KAN-1695 (Anto, 27.12.2026): a
       draft offer nobody changed for 30 days is deleted for good, never one
       a contract was made from (app.sales.daily_jobs). Retention, not a repair.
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
       ``app.configuration_host_registry.CONFIGURATION_HOSTS``, KAN-633). Retention, not a repair.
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
    register_daily_job("integration.dealership_labels", _refresh_dealership_labels)
    register_daily_job("planning.person_labels", _refresh_planning_person_labels)
    register_daily_job("planning.location_labels", _refresh_planning_location_labels)
    register_daily_job("aftersales.order_labels", run_daily_order_labels)
    register_daily_job("aftersales.package_labels", run_daily_package_labels)
    register_daily_job("aftersales.due_date_labels", run_daily_due_date_labels)
    register_daily_job("platform.labour_rate_agreement_labels", refresh_agreement_contact_labels_daily)
    register_daily_job("parts.supplier_labels", run_daily_parts_supplier_labels)
    register_daily_job("parts.location_labels", run_daily_parts_location_labels)
    register_daily_job("valuation.configuration_labels", run_daily_valuation_configuration_labels)
    register_daily_job("worktime.person_labels", _refresh_worktime_person_labels)
    register_daily_job("worktime.break_locations", _refresh_worktime_break_locations)
    register_daily_job("reconciliation.run_all", run_all_daily)
    register_daily_job("inventory.orphaned_reservations.release", run_daily_reservation_sweep)
    # 9b. KAN-724: a stock item a vehicle merge had to leave on the duplicate follows once nothing blocks it.
    register_daily_job("inventory.merged_record_items.repair", run_daily_merged_record_repair)
    # 9c. KAN-812: a release in the planner an order decided (decline, delete, cancel, no-show) and
    #    that did not go through is carried out (ADR-047 addendum).
    register_daily_job("aftersales.booking_releases", run_daily_booking_release_repair)
    # 9d. KAN-814 part 2c: the planner's follow of a technician's start that did not go through
    #    is carried out (ADR-047 addendum).
    register_daily_job("aftersales.work_follows", run_daily_work_follow_repair)
    # 9e. KAN-814 part 2d: the planner's end of a job's work that did not go through.
    register_daily_job("aftersales.work_ends", run_daily_work_end_repair)
    # 9f. KAN-1036: a booking that still names a merged vehicle record moves onto the live one.
    register_daily_job("planning.merged_record_bookings.repair", run_daily_merged_record_booking_repair)
    # 9g. KAN-1339: a car no fact brought to its dealer group's list «Fahrzeuge» is added.
    register_daily_job("vehicle.group_vehicles.fill", run_daily_group_vehicle_fill)
    # 9h. KAN-926: an unreserved car in stock that reached one of its Betrieb's ageing thresholds states it once.
    register_daily_job("inventory.ageing_alerts", run_daily_ageing_alerts)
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
    # 17f. KAN-1695: a draft offer nobody changed for 30 days goes, its lines, previews and deal row with it.
    register_daily_job("sales.drafts.purge_untouched", run_daily_untouched_draft_purge)
    # 18. KAN-599: a provider quote no valuation references goes ten years after it was fetched.
    register_daily_job("valuation.provider_quotes.purge_unused", run_daily_unused_provider_quote_purge)
    # 19. KAN-270 (registered last): a configuration no host ever took goes after 30 days.
    register_daily_job("vehicle.configurations.purge_unattached", _purge_unattached_configurations)
