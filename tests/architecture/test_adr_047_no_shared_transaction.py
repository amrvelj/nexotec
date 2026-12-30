"""Architecture test (KAN-90, G-93): ADR-047 — "a write that spans two
contexts is a call with a compensating action, never a shared
transaction." The import-linter cannot see this rule: a `Session` handed
across `<context>.public` creates an import edge whether or not the callee
commits, so ADR-047 itself says the rule "needs its own test in each
context that makes a cross-context call". This is that test, done once for
every context by reading the source (`ast`, no database).

What it proves:

1. Every function one context imports from another context's `public.py`
   is classified here, exactly once, as one of
   - `_OWN_COMMIT_WRITES` — a cross-context write that commits its own
     transaction (the convention the code calls "Pattern B");
   - `_SHARED_TRANSACTION_EXCEPTIONS` — a write that joins the caller's
     transaction (ADR-047's forbidden shape), tracked as debt. Empty since
     KAN-185, see below;
   - `_RULED_SHARED_TRANSACTIONS` — the same shape, ruled a permanent
     exception by ADR (ADR-109: number allocation, KAN-207);
   - `_READS` — reviewed as reading only.
   A new cross-context call nobody has classified fails by name, and so
   does an entry no context calls any more. Classes, enums, exceptions and
   constants imported across a seam are not calls and are not classified.
2. Every `_OWN_COMMIT_WRITES` entry names the function whose own body
   holds its commit, and that function still calls `.commit()`; the public
   entry point reaches it through functions of its OWN context, followed
   transitively (`consume_valuation_for_contract` commits in `mark_used`,
   `call_capability` in `record_call`, `resolve_vehicle_mdm_by_vin` in
   `create_vehicle_mdm`). Delete the commit, or the call that leads to it,
   and this fails naming the function. A commit reached only through a
   third context's public function does not count.
   A commit home may not take a `commit`/`autocommit` switch a caller could
   turn off (a switch under another name is not recognised), and a
   savepoint's `.commit()` is not a commit.
3. No `_READS` function reaches a write shape this test recognises — a
   session write or commit, a row lock, an outbox/audit/idempotency
   record, SQLAlchemy DML or raw DML text, or an assignment to an
   attribute (the ORM write idiom) — and no
   `_SHARED_TRANSACTION_EXCEPTIONS` function reaches a `.commit()`: a read
   that starts writing has to be classified again, and the tracked debt,
   once it commits on its own, must move to `_OWN_COMMIT_WRITES` (and its
   follow-up ticket be closed).
4. One context reaches another only as `from app.<ctx>.public import
   <name>` — a whole public module, another context's non-public module
   (import-linter forbids it too since KAN-120; this scan names it) or a public function
   exported by assignment (an alias, a lambda, a `partial(...)`) fails,
   since point 1 could not see the call.
   Every package under app/ is one of the fourteen contexts or declared
   wiring (`core`, `api`).

The one debt this test tracked — decided by Anto on 2026-10-07 (KAN-90,
exit criterion 1) — is paid (KAN-185; Anto, 2026-10-31, option A):
`app.sales.public.repoint_contact_transactions`, called inside the
contact merge's own transaction, is gone. The merge publishes
`contact.merged` and Sales' consumer `sales.contact_merged` moves the
duplicate's offers, contracts and deals in its own transaction. `_SHARED_TRANSACTION_EXCEPTIONS` is empty, and
`test_no_shared_transaction_debt_remains` keeps it so: a new entry is a new
debt, Anto's call by name.

Two more found while building KAN-90 were fixed rather than recorded
(Anto, 2026-10-07): the retired `complete_transaction`'s unreachable body,
which wrote the vehicle's custody event inside Sales' transaction, was
deleted; and `call_capability` now writes its log on a session of its own
instead of committing the caller's (a failed catalogue sync used to keep
its half-written rows).

What it does not prove: that the caller makes the call OUTSIDE its own
transaction, in the right order, with an Idempotency-Key and a
compensating action, nor which session a commit runs on — an own-commit
write sharing the caller's session commits whatever the caller has
pending. The behavioural tests cover those per call
(`test_inventory_reservation`, `test_sales_lifecycle_reservation`,
`test_sales_trade_in_valuation_use`, `test_inventory_reservation_sweep`
(KAN-122: Stock's sweep commits each release on its own; since KAN-630 it
reads no Sales row at all, by recording each transaction's statements), and in `test_integration_gateway`
the two KAN-90 tests on the caller's own rows). It does not follow a
write made by assigning to another context's ORM object (rule 1's
territory), and it scans the fourteen contexts only: the composition roots
directly under app/ (main, worker, daily_job_registry, reconciliation_runner) wire contexts
together. scripts/ is scanned separately, at the end of this file: the
migration smoke test's two CI fixtures reach several contexts' internals,
excepted by name in `_SCRIPTS_REACHING_SEVERAL_CONTEXTS` (ADR-140, KAN-342);
any script beyond those fails by name. ADR-091's exception, the legacy
transaction import's shared Sales+Inventory transaction, expired when KAN-79
deleted the script.

Same discipline as test_no_ambient_group_read.py: explicit names with a
reason each, never a whole-module or whole-directory exemption.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP_ROOT = _REPO_ROOT / "app"

# The fourteen bounded contexts (CLAUDE.md). Every package directly under
# app/ is one of these or declared in _NOT_A_CONTEXT, so a new context
# cannot be skipped by the scan without a visible edit here.
_CONTEXTS = frozenset(
    {
        "platform",
        "worktime",
        "planning",
        "contact",
        "vehicle",
        "sales",
        "inventory",
        "valuation",
        "integration",
        "aftersales",
        "parts",
        "finance",
        "reporting",
        "compliance",
    }
)
# app/core is cross-cutting code importing no context (CLAUDE.md rule 8);
# app/api is the router wiring that mounts every context's endpoints.
# Modules directly under app/ (main, worker, daily_job_registry, the other
# *_registry modules, reconciliation_runner, db) are composition roots, not
# contexts.
_NOT_A_CONTEXT = frozenset({"core", "api"})

# A function whose job is to commit must not be able to switch that off.
_COMMIT_SWITCHES = frozenset({"commit", "autocommit"})

# What a read must never reach: session writes, row locks taken in the
# caller's transaction, and the write helpers of app/core.
_SESSION_WRITE_METHODS = frozenset({"add", "add_all", "delete", "flush", "merge", "commit", "with_for_update"})
_WRITE_HELPERS = frozenset(
    {"publish", "publish_event", "record_audit_event", "store_response", "insert", "update", "delete"}
)
_WRITE_SQL = ("insert", "update", "delete", "merge", "truncate")

# Functions a read reaches that assign attributes of plain in-process
# objects, never of a database row: their attribute assignments are not
# writes. Every other write shape is still checked in them.
_IN_PROCESS_STATE = {
    # The per-connection circuit breaker is a dataclass in process memory
    # (resilience.py's own docstring); is_circuit_open half-opens it.
    "app.integration.services.resilience.is_circuit_open",
}

# Cross-context writes that commit their own transaction (ADR-047), keyed
# by the public symbol other contexts import. Value: the function whose own
# body holds the write's commit (the public entry point must reach it
# within its own context), and who calls it. Naming the commit's home, not
# just "a commit somewhere", keeps a conditional second commit from hiding
# the loss of the one that always runs.
_OWN_COMMIT_WRITES = {
    # KAN-217 PR-5 (ADR-204): the send. Platform commits the secure link on
    # its own session; integration the delivery row on its own (an SMS or a
    # WhatsApp message here, an e-mail in mail_sending.send_contact_mail).
    "app.platform.public.issue_document_link": (
        "app.platform.documents.services.document_links.issue_document_link",
        "sales: send_document",
    ),
    "app.integration.public.deliver_message": (
        "app.integration.services.message_delivery._send_on_own_session",
        "sales: send_document",
    ),
    # Stock reservation for a confirmed contract, and its release on
    # cancellation or as the confirmation's compensation (WP-7 PR-4). The
    # orphan sweep moved into inventory (KAN-122) and calls release itself.
    # Since KAN-266 release() and the HTTP endpoint's release_without_key()
    # share `_release`, which holds the commit.
    "app.inventory.public.reserve_for_contract": (
        "app.inventory.services.reservation.reserve_for_contract",
        "sales: confirm_contract",
    ),
    "app.inventory.public.release": (
        "app.inventory.services.reservation._release",
        "sales: cancel_contract, confirm_contract's compensation",
    ),
    # KAN-634: a vehicle merge re-points VehicleParty rows through
    # contact's consumer of `vehicle.vehicle_mdm.merged`, and the vehicle
    # 360's «Allocate to contact» (FR-V-05) is served from the composition
    # root (app/api/v1/vehicle_parties.py) — no context calls either write.
    # A confirmation consumes its trade-in valuation, and reverts it as
    # the compensating action (KAN-101, ADR-074).
    "app.valuation.public.consume_valuation_for_contract": (
        "app.valuation.services.valuation.mark_used",
        "sales: confirm_contract",
    ),
    "app.valuation.public.revert_valuation_use": (
        "app.valuation.services.valuation.revert_use",
        "sales: confirm_contract's compensation",
    ),
    # KAN-631 (ADR-131): Sales tells valuation which contracts carry a
    # valuation — pending before the Sales write commits (released again if
    # it fails), signed and released after — each on a session of its own.
    "app.valuation.public.record_contract_carry_pending": (
        "app.valuation.services.contract_carry.record_pending",
        "sales: a contract starting to carry a valuation (valuation_carry.commit_carrying)",
    ),
    "app.valuation.public.record_contract_carry_signed": (
        "app.valuation.services.contract_carry.record_signed",
        "sales: confirm_contract, after the signing commits",
    ),
    "app.valuation.public.release_contract_carry": (
        "app.valuation.services.contract_carry.record_released",
        "sales: a pending contract's cancel, a replaced valuation, a failed write's compensation",
    ),
    # A VIN resolves to (or creates) the vehicle master record (FR-V-04).
    # Every caller hands it a session of its own — never the request's,
    # whose pending work its commit would land and its race guard's
    # rollback discard — and resolves a lost insert race to the winner's
    # record (FR-V-15).
    # Since KAN-337 the own session is Vehicle's: the public function opens it.
    "app.vehicle.public.resolve_vehicle_mdm_by_vin": (
        "app.vehicle.services.vehicle_mdm.create_vehicle_mdm",
        (
            "inventory: promotion at purchase booking (ADR-103), on Vehicle's own session (KAN-257, KAN-337); "
            "since KAN-189 neither the trade-in nor a valuation creates a record"
        ),
    ),
    # KAN-862 PR-3 (ADR-242 (4)): «the VIN arrives» — Vehicle gives the workshop's configuration its
    # VIN and links it to the record found or created, on Vehicle's own sessions, committed before
    # the workshop re-keys its orders in its own transaction (idempotent, no compensation needed).
    "app.vehicle.public.assign_vin_to_record_configuration": (
        "app.vehicle.services.configuration_vin_arrival.assign_vin_to_record_configuration",
        "aftersales: «VIN eintragen» and «Fahrzeug ist da» with the VIN (KAN-862), Vehicle's own sessions",
    ),
    # KAN-935 (ruling 234) «VIN korrigieren» on the workshop order: Vehicle gives the configuration the
    # corrected VIN and its record on a session of its own, before the workshop moves its orders and stay
    # in its own transaction; the revert is that half's compensation, compare-and-set like it. Each
    # commits once, the plate that went along with the VIN included (KAN-1630).
    "app.vehicle.public.correct_record_configuration_vin": (
        "app.vehicle.services.configuration_vin_correction.correct_record_configuration_vin",
        "aftersales: «VIN korrigieren», on Vehicle's own session; reversed by its revert when the orders cannot follow",
    ),
    "app.vehicle.public.revert_record_configuration_vin_correction": (
        "app.vehicle.services.configuration_vin_correction.revert_record_configuration_vin_correction",
        "aftersales: «VIN korrigieren»'s compensation, on Vehicle's own session",
    ),
    # KAN-535 (ADR-103 as amended): the same for a pre-1981 car's chassis number.
    "app.vehicle.public.resolve_vehicle_mdm_by_chassis_number": (
        "app.vehicle.services.vehicle_mdm.create_vehicle_mdm",
        "inventory: promotion at purchase booking of a pre-1981 car, on Vehicle's own session, as for a VIN",
    ),
    # KAN-557 «VIN korrigieren» (ADR-116): Stock asks Vehicle, which owns the
    # VIN, to rewrite the record and the stock car's configuration on a
    # session of its own, before Stock writes its item; the compensation is
    # the same call with the two VINs swapped.
    "app.vehicle.public.correct_vehicle_vin": (
        "app.vehicle.services.vin_correction.correct_vehicle_vin",
        "inventory: VIN correction on a car in stock, on Vehicle's own session; reversed as its compensation",
    ),
    # KAN-524 (Anto, Q3 A): Stock's consumer of vehicle.vehicle_mdm.merged
    # has the moved stock car's configuration take the survivor's VIN, on
    # Vehicle's own session, before it writes its item; compare-and-set, so a
    # redelivery writes nothing a second time. No compensation: a Stock write
    # that fails is retried with the delivery and normally converges; one that
    # cannot (a racing item took the VIN in that Betrieb) leaves the
    # configuration ahead of the item, which KAN-557's nightly check reports.
    "app.vehicle.public.follow_vehicle_merge_on_configuration": (
        "app.vehicle.services.merge.follow_vehicle_merge_on_configuration",
        "inventory: the merge consumer, on Vehicle's own session; a retried delivery converges",
    ),
    # Sales' Save-and-copy gives a copied offer a configuration of its own
    # (FR-C-11, KAN-188), on a session of its own, and discards it again as
    # the compensation when the copy offer's write fails.
    "app.vehicle.public.copy_configuration_for_host": (
        "app.vehicle.services.configuration.copy_configuration",
        "sales: copy_offer; aftersales: enter_vin's copy for the car the VIN names (KAN-862); each on its own session",
    ),
    "app.vehicle.public.discard_configuration_copy": (
        "app.vehicle.services.configuration.discard_configuration_copy",
        "sales: copy_offer's compensation; aftersales: enter_vin's (KAN-862); each on its own session",
    ),
    # Every provider call writes exactly one integration_call_log row,
    # committed in record_call on the gateway's OWN session, never the
    # caller's (KAN-90; tests/integration/test_integration_gateway.py pins that the
    # caller's rows are left to the caller). A captured payload commits
    # again, only sometimes — which is why the commit's home is named.
    "app.integration.public.call_capability": (
        "app.integration.services.gateway.record_call",
        (
            "inventory: marketplace transmission; vehicle: catalogue seed and daily delta; "
            "valuation: the provider quote (KAN-552)"
        ),
    ),
    # KAN-227: one AI completion through call_capability — the call-log row
    # (with its tokens) commits on the gateway's own session; the caller's
    # session is only read from, never committed.
    "app.integration.public.generate": (
        "app.integration.services.gateway.record_call",
        "inventory: «Text vorschlagen» (KAN-227)",
    ),
    # KAN-215 (FR-AU-23): a user's own mailbox grant is platform's row.
    # Integration links it after the provider answered, then writes the token
    # and its identity row in its own commit; a failure there compensates with
    # the revoke, which is also the user's «Postfach trennen». Each commits
    # its own transaction; the caller commits its own work first.
    "app.platform.public.link_connected_account": (
        "app.platform.identity.services.connected_account.link_connected_account",
        "integration: the mail link flow (KAN-215)",
    ),
    "app.platform.public.revoke_connected_account": (
        "app.platform.identity.services.connected_account.revoke_connected_account",
        "integration: the mail link's compensation and «Postfach trennen» (KAN-215)",
    ),
    # KAN-812 (ADR-047 pattern B): the order in the planner. Aftersales books and moves the
    # order's slots and books its work on a session of its own, planning first, then the
    # order, compensating by a release or a move back; it releases what a decline, a delete,
    # a cancellation or a no-show decided, after the order's commit, each on its own session
    # (services/booking_releases.py, with the daily repair). Planning's one write path
    # commits in `_finish`.
    "app.planning.public.book": (
        "app.planning.services.bookings._finish",
        "aftersales: the order's drop-off/pick-up slot and its work (appointment.py, order_work.py)",
    ),
    "app.planning.public.move": (
        "app.planning.services.bookings._finish",
        "aftersales: moving the order's slot, and moving it back as the compensation (appointment.py)",
    ),
    "app.planning.public.release": (
        "app.planning.services.bookings._finish",
        "aftersales: releases decided by the order (booking_releases.py) and the compensations",
    ),
    # KAN-814 part 2c (decision 43): the planner follows a technician's first start of a job
    # that day, after the clock's commit, on a session of its own (services/work_follows.py,
    # with the daily repair). It commits in its nested `finish`.
    "app.planning.public.follow_work_start": (
        "app.planning.services.work_follow.follow_work_start",
        "aftersales: the planner follows a technician's start (work_follows.py)",
    ),
    # KAN-814 part 2d (decision 85): the planner ends a job's work when its last labour
    # position is done, after the «done»'s commit, on a session of its own (work_ends.py).
    "app.planning.public.end_work_of_job": (
        "app.planning.services.work_follow.end_work_of_job",
        "aftersales: the planner ends a job's work (work_ends.py)",
    ),
}

# ADR-047's forbidden shape, known and tracked as debt. The one entry Anto
# recorded on 2026-10-07 (KAN-90) was paid by KAN-185 (the contact merge's
# legacy-transaction re-point became the `contact.merged` consumer
# `sales.contact_merged`). Empty; a new entry is a new debt, by name.
_SHARED_TRANSACTION_EXCEPTIONS: dict[str, str] = {}

# ADR-047's forbidden shape, RULED a permanent exception by ADR — not debt.
# ADR-109 (Anto, 2026-10-31, KAN-207 option 2: "numbering central … it should
# live in Platform"): a document number is handed out by Platform inside the
# calling module's own transaction, so a document write that fails consumes no
# number (ADR-032, gapless). Checked like the debt above: no commit reachable.
# Number allocation alone; a new entry is a new ADR.
_RULED_SHARED_TRANSACTIONS = {
    "app.platform.public.allocate_number": (
        "ADR-109 — sales: allocate_offer_number and allocate_contract_number (services/numbering.py), inside the "
        "offer's or contract's own transaction; inventory: allocate_stock_number (services/stock_number.py), "
        "inside the stock item's own transaction (KAN-1335); "
        "aftersales: create_order (services/service_order.py), inside the service order's own transaction"
    ),
}

# Reviewed: read only, no commit reachable.
_READS = {
    # KAN-964 PR-4: the article as an order line takes it, the line dialog's search and the articles'
    # numbers and names for the nightly label refresh — SELECTs of Parts' rows; the one rule for a
    # quantity field is a pure function over its arguments.
    "app.parts.public.article_for_line",
    "app.parts.public.search_articles",
    "app.parts.public.article_labels",
    "app.parts.public.check_quantity",
    # KAN-1141: builds the NOT EXISTS Aftersales' nightly reconciliation runs; reads nothing itself.
    "app.parts.public.article_not_of_dealership",
    # KAN-964 PR-6: the service catalogue's article — as a package keeps it, the catalogue's search,
    # and a sister Betrieb's article by its number — SELECTs of Parts' rows.
    "app.parts.public.articles_for_package",
    "app.parts.public.search_articles_for_package",
    "app.parts.public.active_articles_by_number",
    # KAN-259: builds the EXISTS Sales' nightly reconciliation runs; reads nothing itself.
    "app.contact.public.contact_in_group",
    "app.contact.public.contact_is_merged",  # KAN-581: the same, for a row naming a merged contact
    # KAN-123 step 5: what reconciliation checks against `contact`, built by its owner.
    "app.contact.public.contact_exists",
    "app.contact.public.contact_reference_check",
    "app.contact.public.get_contact_or_404",
    "app.contact.public.get_contact_sales_labels",  # KAN-590: label read for sales.contact_labels
    "app.contact.public.contact_display_name",  # KAN-465: formats a read ContactRef, no session
    # KAN-1334: the order's top — the contact's usable phone from its projections, SELECTs only.
    "app.contact.public.contact_phone_to_call",
    "app.contact.public.supplier_contact",  # KAN-465: the purchase booking's SELECT-only read of its supplier
    # KAN-963: Parts' suppliers list — the group's business contacts holding the role, one SELECT.
    "app.contact.public.list_supplier_businesses",
    "app.contact.public.has_usable_domicile_address",
    # KAN-964 criterion 7, KAN-1099: the invoice recipient in the group and the address an invoice goes
    # to (billing, else domicile), on one read of the contact; SELECTs only.
    "app.contact.public.invoice_recipient",
    # KAN-1329: the buyer's domicile, a stock or configured car's facts and a country's name, for the
    # printed offer and Kaufvertrag. SELECTs only.
    "app.contact.public.domicile_address",
    "app.inventory.public.get_stock_item_document_facts",
    "app.platform.public.get_reference_value_label",
    "app.vehicle.public.document_car_facts",
    # KAN-185: Sales' contact.merged consumer follows the survivor's merge chain; a SELECT only.
    "app.contact.public.resolve_live_contact_id",
    "app.integration.public.get_enabled_connection",
    "app.integration.public.get_entitlement",
    # KAN-795 (ADR-206): what Contacts' reconciliation checks against integration's
    # delivery record, built by integration; reads nothing itself.
    "app.integration.public.message_delivery_recipient_reference_check",
    "app.integration.public.resolve_adapter",
    # KAN-925: whether a marketplace refuses a vehicle kind; a constant table, no session.
    "app.integration.public.marketplace_refuses_vehicle_kind",
    # KAN-1665: whether a marketplace's file has a word for a body code; a constant table, no session.
    "app.integration.public.marketplace_lacks_body_style_word",
    # KAN-42: the identification waterfall asks whether VIN decode is entitled.
    "app.integration.public.vin_decode_granted",
    # KAN-552: the valuation's provider quote asks whether the `bewertung` option is granted; a SELECT only.
    "app.integration.public.valuation_granted",
    "app.integration.public.refused_since",  # KAN-1289: reads the connection's own call log
    # KAN-928: the commercial changes Stock stated about a car since a time, from
    # its own published facts; a SELECT only.
    "app.inventory.public.commercial_changes_since",
    "app.inventory.public.get_stock_item_cost_basis",
    "app.inventory.public.get_stock_item_pricing",
    "app.inventory.public.get_stock_item_vehicle",
    "app.inventory.public.margin_amount",  # KAN-1327: arithmetic, no session
    "app.inventory.public.stock_item_deleted_at",  # KAN-926: when Stock deleted the car, a SELECT only
    # KAN-243: builds the actor ReferenceChecks every context's nightly
    # reconciliation runs; reads nothing itself.
    "app.platform.public.actor_reference_checks",
    "app.platform.public.get_active_reference_value_codes",
    # KAN-466: which contact groups the acting Betrieb may set — its switch rows and the
    # platform list, a SELECT only.
    "app.platform.public.contact_group_codes",
    # KAN-200/KAN-410: who may own an open record in a Betrieb (a seller, an
    # advisor) — the user row and their memberships, a SELECT only.
    "app.platform.public.get_active_user_acting_in",
    # KAN-104 item 5: a document without a contact language prints in the Betrieb's default; a SELECT only.
    "app.platform.public.get_dealership_default_correspondence_language",
    "app.platform.public.get_dealership_or_404",
    "app.platform.public.get_ageing_alert_thresholds",  # KAN-926: Stock's nightly check, a SELECT
    # KAN-810: the workshop order's reads of platform — the cash rounding step its total
    # rounds to, a labour category's name, «which labour rate applies here» and the unit
    # labour time is typed in (O18/O19); SELECTs only.
    "app.platform.public.get_dealership_cash_rounding",
    "app.platform.public.get_dealership_payment_terms_days",
    "app.platform.public.labour_category_labels",
    "app.platform.public.labour_categories_of_dealership",
    "app.platform.public.labour_rate_for",
    "app.platform.public.labour_time_unit",
    # KAN-221 (review, 2026-11-18): whether a Betrieb is the platform tenant, so
    # integration's shared-mailbox routes 404 it; a SELECT only.
    "app.platform.public.is_platform_dealership",
    # KAN-371: the History tab's Betrieb and user names, group-scoped; a SELECT only.
    "app.platform.public.get_group_display_labels",
    # KAN-1872: a user's superior, who may read that person's working hours; a SELECT only.
    "app.platform.public.get_line_manager_id",
    # KAN-1873: the people of a Betrieb, with their superiors, for who sees what of an absence; SELECTs only.
    "app.platform.public.list_people",
    # KAN-1873: who decides on a person's absence, and the days nobody works at the person's
    # location (its public holidays and closures); SELECTs only.
    "app.platform.public.list_superiors_of",
    "app.platform.public.get_only_active_location_id",
    "app.platform.public.location_non_working_days",
    # KAN-1882: the days of one Betriebsferien, from which the people's holidays are entered; a SELECT only.
    "app.platform.public.get_company_holidays",
    # KAN-1872: every person's working patterns, for planning's nightly comparison; SELECTs only.
    "app.worktime.public.pattern_states",
    # KAN-1874: the people's hours, breaks and absences per day, for the same comparison; SELECTs only.
    "app.worktime.public.availability_of",
    # KAN-722: the offboarded Betriebe of a group and their sole authors, which the
    # History tab of a group contact hides; a SELECT only.
    "app.platform.public.get_offboarded_audit_attribution",
    # KAN-717: the responsible seller's primary site in the printing Betrieb, for a sales
    # document's letterhead; a SELECT only.
    "app.platform.public.get_primary_location_id",
    # KAN-222: locations' names and Betriebe for integration's nightly location-label
    # refresh; a SELECT only.
    "app.platform.public.get_location_labels",
    # KAN-222: the location a manager binds a connection to, read by (Betrieb, id); a SELECT only.
    "app.platform.public.get_location_or_404",
    # KAN-226 PR-3: a location's published state, for the Business Profile push consumers;
    # a SELECT only.
    "app.platform.public.location_channel_facts",
    "app.platform.public.closed_days_until",  # KAN-226 PR-4: pure date arithmetic, reads nothing
    # KAN-784 (ADR-209): a location's imagery for the Business Profile photo upload — a SELECT,
    # and one image's bytes from the object store; neither writes.
    "app.platform.public.location_channel_images",
    "app.platform.public.read_location_channel_image",
    # KAN-403: users' names for the nightly advisor-label refresh; a SELECT only.
    "app.platform.public.get_user_display_labels",
    # KAN-808 (ADR-214): the planner reads O6/O7 — the location's slot, else the Betrieb's;
    # a SELECT only. register_setting adds a declaration to platform's in-process registry
    # at start-up (planning.public.register_settings, from app/setting_registry.py); no session.
    "app.platform.public.read_setting",
    "app.platform.public.register_setting",
    # KAN-1504 (ADR-519): the public page's Betrieb and location from its code; one SELECT only.
    "app.platform.public.resolve_public_page",
    # KAN-410: the advisor picker — users homed in the Betrieb or members of it; a SELECT only.
    "app.platform.public.list_active_users_acting_in",
    "app.platform.public.list_dealer_manager_emails",
    # KAN-121: a group's Betriebe while its read is on, for Stock's group listing; a SELECT only.
    "app.platform.public.list_group_read_dealerships",
    # KAN-423: the dealer groups a colleague works in, for Contacts' hand-over refusal; a SELECT only.
    "app.platform.public.list_user_dealer_group_ids",
    "app.platform.public.list_user_dealership_ids",
    # Builds a PDF from content Sales supplies; persists nothing.
    "app.platform.public.render_document",
    "app.platform.public.render_standard_text",  # KAN-208: resolves and renders a text, writes nothing
    "app.platform.public.list_standard_text_choices",  # KAN-1329: lists and renders a slot's texts, writes nothing
    # KAN-217 PR-5: the send's reads — the registry (in-process), Contacts'
    # recipient and verdict, integration's refusals before anything is written.
    "app.platform.public.get_message_type",
    "app.platform.public.delivery_of",
    "app.platform.public.text_category_of",
    "app.contact.public.message_recipient",
    "app.integration.public.check_deliverable",
    "app.integration.public.refuse_unless_allowed",
    "app.platform.public.sample_document_link_url",
    # KAN-217 PR-6: the send dialog's reads — the pre-selected channel, each
    # channel's readiness (a SELECT, no provider call) and the delivery chip.
    "app.contact.public.preselected_message_channel",
    "app.integration.public.channel_readiness",
    "app.integration.public.latest_deliveries",
    # KAN-214 (FR-A-26): derives the setup checklist and raises when an item the
    # action needs is incomplete; a SELECT only, nothing written.
    "app.platform.public.require_setup_item_for",
    # KAN-225: what the Betrieb's publishing profile lacks for the website; SELECTs only.
    "app.platform.public.publishing_profile_missing_items",
    "app.platform.public.ui_language_of",  # KAN-585: the enrolment's Accept-Language; a SELECT, no commit
    # KAN-146: Sales' storno consumer re-reads whether Stock holds the car as
    # bought now (delivery is unordered); a SELECT only.
    "app.inventory.public.is_stock_item_purchased",
    # KAN-123 step 3: what Sales', Contacts' and Vehicle's nightly reconciliation
    # checks against Stock's table, built by inventory so its mapped class never
    # leaves it — builds a ReferenceCheck, a StateCheck or an EXISTS; reads nothing itself.
    "app.inventory.public.held_stock_item_check",
    "app.inventory.public.purchased_stock_item_check",
    "app.inventory.public.stock_item_differs_from_holding",
    "app.inventory.public.stock_item_exists",
    "app.inventory.public.stock_item_prices_moved",
    "app.inventory.public.stock_item_cost_known",
    "app.inventory.public.stock_item_reference_check",
    "app.inventory.public.stock_item_reservation_exists",
    "app.inventory.public.stock_item_was_deleted",
    # KAN-225: the public stock projection's reconciliation against Stock's
    # website listings — a StateCheck and an EXISTS; reads nothing itself.
    "app.inventory.public.listed_on_website_check",
    "app.inventory.public.website_listing_exists",
    # KAN-726: the projection on an older revision than Stock stated — an EXISTS; reads nothing itself.
    "app.inventory.public.website_listing_revision_ahead",
    # KAN-123 step 4: what valuation's and Stock's nightly reconciliation checks
    # against Sales' contract table, built by sales so its mapped class never
    # leaves it — builds a ReferenceCheck, a StateCheck or an EXISTS; reads nothing itself.
    "app.sales.public.contract_carries_valuation",
    "app.sales.public.contract_changed_since",
    "app.sales.public.contract_differs_from_projection",
    "app.sales.public.contract_reference_check",
    "app.sales.public.signed_contract_carries_valuation",
    "app.sales.public.uncarried_contract_carries_valuation",
    "app.sales.public.unprojected_contract_check",
    "app.valuation.public.get_valuation_or_404",
    "app.valuation.public.list_valid_valuations_for_vehicle",
    # KAN-189: the trade-in finds a valuation by VIN when the car is not in the register; a SELECT only.
    "app.valuation.public.list_valid_valuations_for_vin",
    # KAN-927 PR-2: Stock's valuations tab lists the car's valuations; a SELECT only.
    "app.valuation.public.list_valuations_for_car",
    # KAN-1265 PR 12 (ADR-432): the purchase's low-km mark reads the trade-in's valuation's km; a SELECT only.
    "app.valuation.public.valuation_mileage",
    # KAN-123 step 2: what Sales' and Stock's nightly reconciliation checks against
    # valuation's table, built by valuation so its mapped class never leaves it —
    # builds a ReferenceCheck or an EXISTS; reads nothing itself.
    "app.valuation.public.valuation_exists",
    "app.valuation.public.valuation_final_offer_differs",
    "app.valuation.public.valuation_not_used",
    "app.valuation.public.valuation_reference_check",
    # KAN-10: offer, stock item and valuation read the configuration they reference.
    "app.vehicle.public.get_configuration_for_host",
    # KAN-724: Stock's daily repair asks which records its live items name are merged; a SELECT only.
    "app.vehicle.public.find_merged_vehicle_ids",
    # KAN-535: promotion asks whether a pre-1981 car already has its record before it writes; a SELECT only.
    "app.vehicle.public.find_vehicle_mdm_by_chassis_number",
    # KAN-862 PR-3b: «Fahrzeug ist da» with the VIN asks which record the VIN names before it writes; a SELECT only.
    "app.vehicle.public.find_record_for_configuration_vin",
    # KAN-535: «VIN korrigieren» asks which record a corrected chassis number would collide with; a SELECT only.
    "app.vehicle.public.find_vehicle_mdm_carrying_corrected_vin",
    # KAN-534: Stock's nightly refresh reads its configurations' labels; a SELECT only.
    "app.vehicle.public.get_configuration_labels",
    # KAN-925: Stock's marketplace feed reads its configurations' make, model and equipment; SELECTs only.
    "app.vehicle.public.get_configuration_listing_facts",
    # KAN-925: the feed's fallback for a car without a configuration — the record's catalogue make, model and kind; SELECTs only.
    "app.vehicle.public.get_vehicle_listing_facts",
    "app.vehicle.public.stammnummern",  # KAN-950: the Stammnummer of each record named, a SELECT
    "app.vehicle.public.has_vehicle_data_connection",  # KAN-862: is a vehicle-data connection enabled, a read
    # KAN-552: the valuation's provider quote reads the car's FzKey, OptKeys and connection; a SELECT only.
    "app.vehicle.public.get_provider_valuation_input",
    "app.vehicle.public.get_vehicle_equipment",
    "app.vehicle.public.get_vehicle_mdm_or_404",
    # KAN-813: the car's current mileage beside «Fahrzeug ist da» and on the stay; a SELECT only.
    "app.vehicle.public.current_mileage",
    "app.vehicle.public.latest_odometer_reading",  # KAN-1653: the same reading with its date, a SELECT
    # KAN-84: vehicle labels for contact's VehicleParty, batched.
    "app.vehicle.public.get_vehicle_summaries",
    # KAN-706: the trade-in consumers read the contact's rows on every record of a
    # merge chain whose party move may not have run; a SELECT per link, no commit.
    "app.vehicle.public.merged_vehicle_chain",
    # KAN-634: contact's vehicle-merged consumer follows the merge chain; a SELECT only.
    "app.vehicle.public.resolve_merged_vehicle_id",
    "app.vehicle.public.has_current_energy_rating",
    "app.vehicle.public.match_vehicle",
    # KAN-123 step 6: what reconciliation checks against `vehicle_mdm` and
    # `vehicle_configuration`, built by their owner; each reads nothing itself.
    "app.vehicle.public.configuration_exists",
    "app.vehicle.public.configuration_has_record",
    "app.vehicle.public.configuration_names_another_record",  # KAN-935: an EXISTS, reads nothing itself
    "app.vehicle.public.configuration_held_by_another_host",  # KAN-862: which hosts hold it, SELECTs only
    "app.vehicle.public.configuration_reference_check",
    "app.vehicle.public.configuration_untaken",
    "app.vehicle.public.configuration_vin_distinct_from",
    "app.vehicle.public.configuration_vin_of",  # KAN-1805: a scalar subquery for reconciliation, SELECT only
    "app.vehicle.public.vehicle_is_merged",
    "app.vehicle.public.vehicle_reference_check",
    "app.vehicle.public.vehicle_vin_differs",
    "app.vehicle.public.vehicle_vin_distinct_from",
    "app.vehicle.public.vehicle_vin_of",  # KAN-1805: as configuration_vin_of
    # KAN-1129 (superseding ADR-085): a plate read is no longer audited, so these commit nothing —
    # SELECTs of the group's plate register (the hand-over check also names the other car).
    "app.vehicle.public.check_plate_handover",
    "app.vehicle.public.normalise_kontrollschild",  # KAN-1379: a spelling, no session
    "app.vehicle.public.sale_plate_applied",  # KAN-1379: an EXISTS for reconciliation, reads nothing itself
    "app.vehicle.public.check_order_plate",
    "app.vehicle.public.known_cars_by_plate",
    "app.vehicle.public.current_plates",
    "app.vehicle.public.current_plate_for_billing_package",
    "app.vehicle.public.search_targets",
    # KAN-1321: «Treibstoff», «Getriebe» and «PS» of Stock's cars — SELECTs of configurations and variants.
    "app.vehicle.public.stock_list_facts",
    # KAN-1339 (ADR-043 as amended): the dealer group of a Betrieb and the Betriebe of the caller's group, SELECTs
    # of ids; and what Vehicle's reconciliation checks against each owner's rows, built by the owner.
    "app.platform.public.dealer_group_ids_of",
    "app.platform.public.dealership_ids_of_group",
    "app.inventory.public.stock_item_vehicle_check",
    "app.aftersales.public.service_order_vehicle_check",
    "app.valuation.public.valuation_vehicle_check",
    "app.sales.public.offer_trade_in_vehicle_check",
    "app.sales.public.contract_trade_in_vehicle_check",
    "app.contact.public.vehicle_party_vehicle_check",
    "app.vehicle.public.vin_targets",  # KAN-1263: the cars a whole VIN names, SELECTs only
    # KAN-812: the order's bookings as planning holds them now (a SELECT), and what Aftersales'
    # reconciliation checks against `planning_booking`, built by planning (ADR-221 T6).
    "app.planning.public.bookings_of_reference",
    "app.planning.public.booking_reference_check",
    "app.planning.public.booking_starts_elsewhere",
    # KAN-814: the technician's planner person and its counted-time factor (a SELECT).
    "app.planning.public.person_of_user",
    # KAN-1389: Planning's list entries a job's needs name (SELECTs), O6 at a location (a setting read),
    # and the ReferenceCheck Aftersales' reconciliation runs against them (ADR-221 T6) — none writes.
    "app.planning.public.list_entries_of",
    "app.planning.public.all_list_entries",
    "app.planning.public.grid_minutes_or_none",
    "app.planning.public.list_entry_not_of_dealership",
    # KAN-123 step 7: what reconciliation checks against `dealer_group`,
    # `dealership`, `location` and `user`, built by platform so its mapped
    # classes never leave it — a ReferenceCheck, an EXISTS or a scalar
    # subquery, each reading nothing itself; and two plain SELECTs by id for
    # Contacts' vehicle-party stamp classification, no commit.
    "app.platform.public.dealer_group_reference_check",
    "app.platform.public.dealership_exists",
    "app.platform.public.dealership_group_of",
    "app.platform.public.dealership_vat_rate_of",
    "app.platform.public.dealership_outside_group",
    "app.platform.public.dealership_reference_check",
    "app.platform.public.document_link_reference_check",  # KAN-795: a builder, reads nothing itself
    "app.platform.public.find_dealer_group_ids",
    "app.platform.public.find_dealership_group_ids",
    "app.platform.public.location_reference_check",
    "app.platform.public.labour_rate_category_reference_check",  # KAN-810: a builder, reads nothing itself
    "app.platform.public.number_known_to_range_check",  # KAN-1335: a builder; its check only SELECTs
    "app.platform.public.user_is_deactivated",
    "app.platform.public.user_reference_check",
    # KAN-215: whether a mailbox grant is still live (one SELECT), and the
    # worker's wiring of the mailbox providers' revokers (an in-process
    # registry, no database).
    "app.platform.public.connected_account_states",
    "app.platform.public.register_grant_revoker",
    # KAN-217: Sales' contact message types into the send dialog's
    # in-process registry, at start-up (no database).
    "app.platform.public.register_message_type",
    # KAN-217 PR-4: Sales' document sources for secure links into the same
    # in-process registry, at start-up (no database).
    "app.platform.public.register_document_source",
}


# --- source resolution -------------------------------------------------

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def _context_of(module: str) -> str:
    return module.split(".")[1]


def _module_file(module: str, root: Path) -> Path | None:
    parts = module.split(".")
    as_file = root.parent.joinpath(*parts).with_suffix(".py")
    if as_file.is_file():
        return as_file
    as_package = root.parent.joinpath(*parts, "__init__.py")
    return as_package if as_package.is_file() else None


@cache
def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def _absolute(node: ast.ImportFrom, importer: str) -> str | None:
    if node.level == 0:
        return node.module
    base = importer.split(".")[: -node.level]
    return ".".join(base + ([node.module] if node.module else []))


def _import_map(nodes: list[ast.stmt] | ast.AST, importer: str) -> dict[str, tuple[str, str | None]]:
    """local name -> (module, attribute). attribute None: the name is a
    module itself (`from app.x import services` / `import app.x as y`)."""

    found: dict[str, tuple[str, str | None]] = {}
    walked = nodes if isinstance(nodes, list) else [nodes]
    for top in walked:
        for node in ast.walk(top):
            if isinstance(node, ast.ImportFrom):
                module = _absolute(node, importer)
                if module is None or not module.startswith("app."):
                    continue
                for alias in node.names:
                    found[alias.asname or alias.name] = (module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app.") and alias.asname:
                        found[alias.asname] = (alias.name, None)
    return found


def _resolve(module: str, name: str, root: Path, depth: int = 0) -> tuple[str, ast.stmt] | None:
    """Follows re-exports to the defining module. Returns (module, node)."""

    if depth > 10:
        return None
    path = _module_file(module, root)
    if path is None:
        return None
    tree = _parse(path)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return module, node
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return module, node
    target = _import_map(tree.body, module).get(name)
    if target is not None:
        source_module, attribute = target
        if attribute is None:
            return None
        # A submodule (`from app.x import services`) resolves to nothing.
        return _resolve(source_module, attribute, root, depth + 1)
    return None


def _callee(call: ast.Call, module: str, local_imports: dict, root: Path) -> tuple[str, _FunctionNode] | None:
    """The function a call resolves to, if it is defined in `module`'s own
    context. Calls into other contexts are their own seam and are judged
    by their own classification, not followed."""

    func = call.func
    resolved: tuple[str, ast.stmt] | None = None
    if isinstance(func, ast.Name):
        target = local_imports.get(func.id)
        if target is None:
            resolved = _resolve(module, func.id, root)
        elif target[1] is not None:
            resolved = _resolve(target[0], target[1], root)
    elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        target = local_imports.get(func.value.id)
        if target is not None:
            owner = target[0] if target[1] is None else f"{target[0]}.{target[1]}"
            if _module_file(owner, root) is not None:
                resolved = _resolve(owner, func.attr, root)
    if resolved is None:
        return None
    callee_module, node = resolved
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    if _context_of(callee_module) != _context_of(module):
        return None
    return callee_module, node


def _savepoint_names(function: _FunctionNode) -> set[str]:
    """Names bound to a savepoint (`sp = db.begin_nested()`), whose
    `.commit()` releases the savepoint and commits nothing."""

    return {
        target.id
        for node in ast.walk(function)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "begin_nested"
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _commits_directly(function: _FunctionNode) -> bool:
    """A `<session>.commit()` in the function's own body. A savepoint's
    `db.begin_nested().commit()` (a call's result, or a name bound to one)
    commits nothing."""

    savepoints = _savepoint_names(function)
    for node in ast.walk(function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "commit"):
            continue
        receiver = node.func.value
        if isinstance(receiver, ast.Call) or (isinstance(receiver, ast.Name) and receiver.id in savepoints):
            continue
        return True
    return False


def _writes_directly(module: str, function: _FunctionNode, root: Path) -> bool:
    """The write shapes a reviewed read must not contain: a session write or
    commit, a row lock (`with_for_update` as a call or a keyword), a write
    helper of app/core or SQLAlchemy's DML constructs (also through an
    import alias), raw DML text, or an assignment to an attribute — the
    ORM's own write idiom, flushed by whoever commits next."""

    path = _module_file(module, root)
    assert path is not None
    imports = {**_import_map(_parse(path).body, module), **_import_map(function, module)}
    in_process_state = f"{module}.{function.name}" in _IN_PROCESS_STATE
    for node in ast.walk(function):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and not in_process_state:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Attribute) for target in targets):
                return True
        if not isinstance(node, ast.Call):
            continue
        if any(keyword.arg == "with_for_update" for keyword in node.keywords):
            return True
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in _SESSION_WRITE_METHODS:
            return True
        if isinstance(func, ast.Name):
            original = imports.get(func.id, (None, func.id))[1] or func.id
            if func.id in _WRITE_HELPERS or original in _WRITE_HELPERS:
                return True
            if func.id == "text" and node.args and isinstance(node.args[0], ast.Constant):
                statement = str(node.args[0].value).lstrip().lower()
                if statement.startswith(_WRITE_SQL):
                    return True
    return False


def _commit_switch(function: _FunctionNode) -> str | None:
    arguments = function.args
    for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]:
        if argument.arg in _COMMIT_SWITCHES:
            return argument.arg
    return None


def _reaches(
    module: str,
    function: _FunctionNode,
    root: Path,
    stop: Callable[[str, _FunctionNode], bool],
    seen: set | None = None,
) -> bool:
    """True when `stop` holds for `function` or for any function of the
    same context it calls, followed transitively."""

    seen = set() if seen is None else seen
    key = (module, function.name, function.lineno)
    if key in seen:
        return False
    seen.add(key)
    if stop(module, function):
        return True
    path = _module_file(module, root)
    assert path is not None
    local_imports = {**_import_map(_parse(path).body, module), **_import_map(function, module)}
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            callee = _callee(node, module, local_imports, root)
            if callee is not None and _reaches(callee[0], callee[1], root, stop, seen):
                return True
    return False


def _reaches_commit(module: str, function: _FunctionNode, root: Path) -> bool:
    return _reaches(module, function, root, lambda _m, f: _commits_directly(f))


def _public_function(symbol: str, root: Path) -> tuple[str, _FunctionNode]:
    module, _, name = symbol.rpartition(".")
    resolved = _resolve(module, name, root)
    assert resolved is not None, f"{symbol} no longer exists — update the classification in this test."
    defining_module, node = resolved
    assert isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)), f"{symbol} is not a function."
    return defining_module, node


# --- the scan ----------------------------------------------------------


def _package_problems(root: Path, contexts: frozenset[str]) -> list[str]:
    return [
        f"app/{path.name}/ is neither one of the bounded contexts nor declared in _NOT_A_CONTEXT."
        for path in sorted(root.iterdir())
        if path.is_dir()
        and (path / "__init__.py").is_file()
        and path.name not in contexts
        and path.name not in _NOT_A_CONTEXT
    ]


def _cross_context_imports(root: Path, contexts: frozenset[str]) -> tuple[dict[str, set[str]], list[str]]:
    """public symbol -> importing files; plus imports the scan cannot see:
    a public module imported whole, or another context's non-public module
    (before KAN-120 import-linter forbade only models/services/api, so a
    `consumers` or `daily_jobs` import slipped past it; it forbids every
    module but public now, and this scan still names the import itself)."""

    imported: dict[str, set[str]] = {}
    unseeable: list[str] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root.parent)
        if len(relative.parts) < 3 or relative.parts[1] not in contexts:
            continue
        context = relative.parts[1]
        importer = ".".join(relative.with_suffix("").parts)
        for node in ast.walk(_parse(path)):
            if isinstance(node, ast.ImportFrom):
                module = _absolute(node, importer) or ""
                parts = module.split(".")
                if len(parts) < 2 or parts[0] != "app" or parts[1] == context or parts[1] not in contexts:
                    continue
                if module.endswith(".public"):
                    for alias in node.names:
                        imported.setdefault(f"{module}.{alias.name}", set()).add(str(relative))
                elif len(parts) == 2 and all(alias.name == "public" for alias in node.names):
                    unseeable.append(f"{relative}:{node.lineno} `from {module} import public`")
                else:
                    names = ", ".join(alias.name for alias in node.names)
                    unseeable.append(f"{relative}:{node.lineno} `from {module} import {names}`")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if len(parts) >= 2 and parts[0] == "app" and parts[1] != context and parts[1] in contexts:
                        unseeable.append(f"{relative}:{node.lineno} `import {alias.name}`")
    return imported, unseeable


def _cross_context_functions(root: Path, contexts: frozenset[str]) -> tuple[dict[str, set[str]], list[str]]:
    """public function -> importing files; plus public symbols the scan
    cannot classify (an assignment alias such as `x = _services.x`)."""

    imported, _ = _cross_context_imports(root, contexts)
    functions: dict[str, set[str]] = {}
    problems: list[str] = []
    for symbol, files in imported.items():
        module, _, name = symbol.rpartition(".")
        resolved = _resolve(module, name, root)
        assert resolved is not None, f"{symbol} is imported by {sorted(files)} but cannot be resolved."
        node = resolved[1]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[symbol] = files
        elif isinstance(node, ast.Assign) and isinstance(node.value, (ast.Name, ast.Attribute, ast.Lambda, ast.Call)):
            problems.append(
                f"{symbol} is exported by assignment, which this test cannot follow — export it with `def` or "
                "an import in public.py."
            )
    return functions, problems


def _classification_problems(
    root: Path,
    own_commit: dict[str, tuple[str, str]],
    exceptions: dict[str, str] | set[str],
    reads: set[str],
    contexts: frozenset[str] = _CONTEXTS,
) -> list[str]:
    problems: list[str] = []
    classified = [*own_commit, *exceptions, *reads]
    for symbol in sorted({s for s in classified if classified.count(s) > 1}):
        problems.append(f"{symbol} is classified more than once.")

    calls, problems_with_exports = _cross_context_functions(root, contexts)
    problems.extend(problems_with_exports)
    for symbol in sorted(set(calls) - set(classified)):
        problems.append(
            f"{symbol} is called across a context seam by {sorted(calls[symbol])} but is not classified. "
            "Add it to _OWN_COMMIT_WRITES (it must commit its own transaction, ADR-047) or _READS."
        )
    for symbol in sorted(set(classified) - set(calls)):
        problems.append(f"{symbol} is classified but no other context calls it any more — remove the entry.")

    for symbol, (commits_in, _reason) in sorted(own_commit.items()):
        if symbol not in calls:
            continue
        module, function = _public_function(symbol, root)
        home_module, _, home_name = commits_in.rpartition(".")
        home = _resolve(home_module, home_name, root)
        if home is None or not isinstance(home[1], (ast.FunctionDef, ast.AsyncFunctionDef)):
            problems.append(f"{symbol}: its commit's home {commits_in} no longer exists — update this test.")
            continue
        target = (home[0], home[1].name)
        switch = _commit_switch(home[1])
        if switch is not None:
            problems.append(
                f"{symbol}: {commits_in} takes a `{switch}` parameter, so a caller can switch its commit off and "
                "join the write to its own transaction (ADR-047). Classify the write by what callers pass."
            )
        elif not _commits_directly(home[1]):
            problems.append(
                f"{symbol} is a cross-context write but {commits_in} no longer commits — the write would join "
                "the caller's transaction (ADR-047)."
            )
        elif not _reaches(module, function, root, lambda m, f, target=target: (m, f.name) == target):
            problems.append(
                f"{symbol} ({module}.{function.name}) no longer reaches {commits_in}, where its commit lives — "
                "the write would join the caller's transaction (ADR-047)."
            )
    for symbol in sorted(exceptions):
        if symbol in calls:
            module, function = _public_function(symbol, root)
            if _reaches_commit(module, function, root):
                problems.append(
                    f"{symbol} now commits its own transaction — move it to _OWN_COMMIT_WRITES and close "
                    "its follow-up ticket."
                )
    for symbol in sorted(reads):
        if symbol in calls:
            module, function = _public_function(symbol, root)
            if _reaches(module, function, root, lambda m, f: _writes_directly(m, f, root)):
                problems.append(
                    f"{symbol} is classified as a read but reaches a write (session write, row lock, outbox, "
                    "audit or idempotency record) — classify it again."
                )
    return problems


def test_every_cross_context_call_is_classified_and_own_commit_writes_commit() -> None:
    problems = _classification_problems(
        _APP_ROOT, _OWN_COMMIT_WRITES, {**_SHARED_TRANSACTION_EXCEPTIONS, **_RULED_SHARED_TRANSACTIONS}, _READS
    )
    assert not problems, "ADR-047:\n" + "\n".join(problems)


def test_every_app_package_is_a_context_or_declared_wiring() -> None:
    problems = _package_problems(_APP_ROOT, _CONTEXTS)
    assert not problems, "\n".join(problems)


def test_cross_context_public_modules_are_imported_by_name() -> None:
    _, unseeable = _cross_context_imports(_APP_ROOT, _CONTEXTS)
    assert not unseeable, (
        "Import another context's public functions by name (`from app.<ctx>.public import f`) so the "
        "ADR-047 classification can see each call:\n" + "\n".join(unseeable)
    )


def test_no_shared_transaction_debt_remains() -> None:
    """KAN-90's exit criterion 3 named the one debt; KAN-185 paid it. No
    cross-context write joins its caller's transaction as tracked debt: a
    new one is named here by Anto's decision, never silently exempt."""

    assert _SHARED_TRANSACTION_EXCEPTIONS == {}


def test_the_ruled_shared_transaction_is_number_allocation_alone() -> None:
    """ADR-109 rules number allocation, and nothing else, a shared transaction:
    a second entry is a second ADR, never a quiet addition here."""

    assert set(_RULED_SHARED_TRANSACTIONS) == {"app.platform.public.allocate_number"}
    assert all(reason.startswith("ADR-109") for reason in _RULED_SHARED_TRANSACTIONS.values())


# --- self-tests: the guard catches what it claims to catch --------------


def _write(root: Path, files: dict[str, str]) -> Path:
    app = root / "app"
    for relative, source in files.items():
        path = app / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    return app


_FIXTURE = {
    "stock/__init__.py": "",
    "stock/public.py": "from app.stock.services import reserve, peek, relay\n",
    "stock/services.py": (
        "def reserve(db):\n    db.add(1)\n    db.commit()\n\n"
        "def _save(db):\n    db.commit()\n\n"
        "def _capture(db):\n    if db.capture:\n        db.commit()\n\n"
        "def relay(db):\n    db.add(1)\n    _save(db)\n    _capture(db)\n\n"
        "def peek(db):\n    return db.get(1)\n"
    ),
    "sales/__init__.py": "",
    "sales/contract.py": (
        "from app.stock.public import reserve, peek, relay\n\n"
        "def confirm(db):\n    reserve(db)\n    relay(db)\n    return peek(db)\n"
    ),
}
_FIXTURE_WRITES = {
    "app.stock.public.reserve": ("app.stock.services.reserve", "sales: confirm"),
    "app.stock.public.relay": ("app.stock.services._save", "sales: confirm"),
}
_FIXTURE_READS = {"app.stock.public.peek"}
_FIXTURE_CONTEXTS = frozenset({"stock", "sales", "ledger"})


def _fixture_problems(app: Path, writes: dict, exceptions: dict | set, reads: set) -> list[str]:
    return _classification_problems(app, writes, exceptions, reads, _FIXTURE_CONTEXTS)


def _replace(source: str, old: str, new: str) -> str:
    assert old in source, old
    return source.replace(old, new, 1)


def test_self_test_a_well_formed_tree_passes(tmp_path: Path) -> None:
    app = _write(tmp_path, _FIXTURE)
    assert _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS) == []


def test_self_test_a_write_with_its_commit_removed_fails(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"], "    db.add(1)\n    db.commit()\n", "    db.add(1)\n"
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.reserve" in problems[0] and "no longer commits" in problems[0]


def test_self_test_a_conditional_commit_elsewhere_does_not_hide_the_lost_one(tmp_path: Path) -> None:
    """The shape call_capability has: record_call always commits, a
    captured payload sometimes commits again. Losing the first must fail
    even though the second is still reachable."""

    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"], "def _save(db):\n    db.commit()", "def _save(db):\n    db.flush()"
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.relay" in problems[0] and "_save no longer commits" in problems[0]


def test_self_test_a_write_that_stops_calling_its_commit_home_fails(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(files["stock/services.py"], "    _save(db)\n", "")
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.relay" in problems[0] and "no longer reaches" in problems[0]


def test_self_test_an_unclassified_cross_context_call_fails(tmp_path: Path) -> None:
    app = _write(tmp_path, _FIXTURE)
    writes = {"app.stock.public.reserve": _FIXTURE_WRITES["app.stock.public.reserve"]}
    problems = _fixture_problems(app, writes, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.relay" in problems[0] and "not classified" in problems[0]


def test_self_test_a_stale_entry_fails(tmp_path: Path) -> None:
    app = _write(tmp_path, _FIXTURE)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS | {"app.stock.public.gone"})
    assert len(problems) == 1 and "app.stock.public.gone" in problems[0] and "no other context calls it" in problems[0]


def test_self_test_a_read_that_commits_fails(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] += "\ndef sneaky(db):\n    db.commit()\n"
    files["stock/public.py"] = "from app.stock.services import reserve, peek, relay, sneaky\n"
    files["sales/contract.py"] = _replace(files["sales/contract.py"], "peek, relay", "peek, relay, sneaky")
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS | {"app.stock.public.sneaky"})
    assert len(problems) == 1 and "sneaky" in problems[0] and "read" in problems[0]


def test_self_test_a_shared_transaction_exception_that_starts_committing_fails(tmp_path: Path) -> None:
    app = _write(tmp_path, _FIXTURE)
    writes = {"app.stock.public.relay": _FIXTURE_WRITES["app.stock.public.relay"]}
    problems = _fixture_problems(app, writes, {"app.stock.public.reserve"}, _FIXTURE_READS)
    assert len(problems) == 1 and "move it to _OWN_COMMIT_WRITES" in problems[0]


def test_self_test_a_commit_home_in_another_context_is_not_followed(tmp_path: Path) -> None:
    """A write whose only commit is a third context's public function does
    not commit its own transaction — the third context's commit is judged
    at its own seam."""

    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"],
        "def _save(db):\n    db.commit()",
        "from app.ledger.public import book\n\ndef _save(db):\n    book(db)",
    )
    files["ledger/__init__.py"] = ""
    files["ledger/public.py"] = "def book(db):\n    db.commit()\n"
    app = _write(tmp_path, files)
    writes = {**_FIXTURE_WRITES, "app.stock.public.relay": ("app.ledger.public.book", "sales: confirm")}
    problems = _fixture_problems(app, writes, set(), _FIXTURE_READS)
    # stock now imports ledger.public too, so `book` needs a classification
    # of its own; relay must still be reported as not reaching its commit.
    assert any("app.stock.public.relay" in p and "no longer reaches" in p for p in problems), problems


def test_self_test_a_module_level_public_import_is_reported(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["sales/other.py"] = "from app.stock import public\n"
    app = _write(tmp_path, files)
    _, unseeable = _cross_context_imports(app, _FIXTURE_CONTEXTS)
    assert unseeable == ["app/sales/other.py:1 `from app.stock import public`"]


def test_self_test_a_non_public_cross_context_import_is_reported(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["sales/other.py"] = "from app.stock.services import reserve\n"
    app = _write(tmp_path, files)
    _, unseeable = _cross_context_imports(app, _FIXTURE_CONTEXTS)
    assert unseeable == ["app/sales/other.py:1 `from app.stock.services import reserve`"]


def test_self_test_a_read_that_writes_without_committing_fails(tmp_path: Path) -> None:
    """The shape ADR-047 forbids: a "read" whose write joins the caller's
    transaction."""

    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"],
        "def peek(db):\n    return db.get(1)",
        "def peek(db):\n    db.add(2)\n    return db.get(1)",
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.peek" in problems[0] and "reaches a write" in problems[0]


def test_self_test_a_commit_home_with_a_commit_switch_fails(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"],
        "def reserve(db):\n    db.add(1)\n    db.commit()",
        "def reserve(db, commit=True):\n    db.add(1)\n    if commit:\n        db.commit()",
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.reserve" in problems[0] and "`commit` parameter" in problems[0]


def test_self_test_a_savepoint_commit_is_not_a_commit(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"],
        "    db.add(1)\n    db.commit()\n",
        "    db.add(1)\n    db.begin_nested().commit()\n",
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.reserve" in problems[0] and "no longer commits" in problems[0]


def test_self_test_an_assignment_alias_export_is_reported(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/public.py"] += "from app.stock import services as _services\nhidden = _services.reserve\n"
    files["sales/contract.py"] = _replace(files["sales/contract.py"], "peek, relay", "peek, relay, hidden")
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.hidden" in problems[0] and "by assignment" in problems[0]


def test_self_test_an_undeclared_app_package_is_reported(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["newctx/__init__.py"] = ""
    app = _write(tmp_path, files)
    assert _package_problems(app, _FIXTURE_CONTEXTS) == [
        "app/newctx/ is neither one of the bounded contexts nor declared in _NOT_A_CONTEXT."
    ]


@pytest.mark.parametrize(
    "body",
    [
        "    row = db.get(1)\n    row.price = 0\n    return row",
        '    return db.execute(text("UPDATE stock SET price = 0"))',
        "    row = db.get(1)\n    db.refresh(row, with_for_update=True)\n    return row",
        "    emit(db, 1)\n    return db.get(1)",
        "    return db.execute(delete(1))",
    ],
    ids=["attribute-assignment", "raw-dml-text", "refresh-row-lock", "aliased-outbox-publish", "sqlalchemy-delete"],
)
def test_self_test_a_read_with_another_write_shape_fails(tmp_path: Path, body: str) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"],
        "def peek(db):\n    return db.get(1)",
        f"from app.core.outbox import publish as emit\n\ndef peek(db):\n{body}",
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.peek" in problems[0] and "reaches a write" in problems[0]


def test_self_test_a_savepoint_bound_to_a_name_is_not_a_commit(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/services.py"] = _replace(
        files["stock/services.py"],
        "    db.add(1)\n    db.commit()\n",
        "    savepoint = db.begin_nested()\n    db.add(1)\n    savepoint.commit()\n",
    )
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.reserve" in problems[0] and "no longer commits" in problems[0]


def test_self_test_a_partial_export_is_reported(tmp_path: Path) -> None:
    files = dict(_FIXTURE)
    files["stock/public.py"] += (
        "from functools import partial\nfrom app.stock.services import reserve as _reserve\n"
        "hidden = partial(_reserve)\n"
    )
    files["sales/contract.py"] = _replace(files["sales/contract.py"], "peek, relay", "peek, relay, hidden")
    app = _write(tmp_path, files)
    problems = _fixture_problems(app, _FIXTURE_WRITES, set(), _FIXTURE_READS)
    assert len(problems) == 1 and "app.stock.public.hidden" in problems[0] and "by assignment" in problems[0]


# --- scripts/ (KAN-106; ADR-140) ----------------------------------------
#
# The import-linter's root package is `app` and the scan above walks the
# fourteen contexts, so a script under scripts/ that reaches into two
# contexts' internals is seen by neither. This scan does. KAN-106 found the
# legacy transaction import (scripts/migrate_transaction_rows.py), excepted by
# ADR-091 until it was deleted (KAN-79, Anto 2026-11-02: the old system's
# sales are not imported, so ADR-091 expired). What is left excepted is the
# migration smoke test's two CI fixtures (ADR-140), named here with exactly
# what they import — the same discipline as above: exact names, a reason
# each, never a whole-directory exemption.

_SCRIPTS_ROOT = _REPO_ROOT / "scripts"
# The internals a script would reach for to write a context's rows: its
# models and services (a script has no `api` to call). Narrower than the
# import-linter's contracts, which forbid every module but public (KAN-120)
# and cover app/ only.
_CONTEXT_INTERNALS = frozenset({"models", "services"})


@dataclass(frozen=True)
class _ScriptReach:
    """What a script that reaches several contexts' internals imports, and
    whether it commits — pinned exactly, so a widening is a visible edit."""

    modules: frozenset[str]
    commits: bool
    reason: str


# Every script that imports the internals of two or more contexts, with
# exactly what it imports and what it does with it: the migration smoke
# test's CI fixtures, which never run against a real database, excepted by
# ADR-140 (KAN-342). A new script that reaches two
# contexts fails by name, and so does a recorded one whose imports change.
_SCRIPTS_REACHING_SEVERAL_CONTEXTS: dict[str, _ScriptReach] = {
    "seed_migration_smoke_test.py": _ScriptReach(
        frozenset(
            {
                "app.contact.models.contact",
                "app.platform.organisation.models.dealership",
            }
        ),
        commits=True,
        reason=(
            "CI only: inserts one consistent row per table into contact, platform and vehicle in one "
            "commit, through the ORM and not the services on purpose (its docstring), so the migration round "
            "trip runs over data. A test fixture, never run against a real database. Excepted by ADR-140 "
            "(KAN-342): named and bounded, a CI fixture only. Its vehicle catalogue chain lives in "
            "migration_smoke_test_catalogue.py (KAN-688), which imports vehicle only and never commits: the "
            "seed's one commit writes it. KAN-697: with --upgrade-from-main the same commit writes a vehicle-mdm "
            "record (that helper) and a vehicle_party row (migration_smoke_test_vehicle_party.py, contact only)"
        ),
    ),
    "verify_migration_smoke_test_seed.py": _ScriptReach(
        frozenset(
            {
                "app.contact.models.contact",
                "app.contact.models.vehicle_party",
                "app.platform.organisation.models.dealership",
                "app.platform.identity.models.user",
                "app.vehicle.models.catalogue",
                "app.vehicle.models.provider",
                "app.vehicle.models.vehicle_mdm",
            }
        ),
        commits=False,
        reason=(
            "CI only, reads only (no commit): checks the rows seed_migration_smoke_test.py wrote survived the "
            "upgrade, by their fixed values. Excepted by ADR-140 (KAN-342): named and bounded, a CI fixture only. "
            "KAN-697 added the party row the upgrade-from-main seed writes (migration_smoke_test_vehicle_party.py, "
            "contact only) and the vehicle-mdm record it names (migration_smoke_test_catalogue.py, vehicle only)"
        ),
    ),
}


def _script_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)


def _context_internal_imports(path: Path, contexts: frozenset[str]) -> frozenset[str]:
    """The `app.<context>.<models|services>.<module>` modules a file imports,
    at module level or inside a function, by any of the three spellings
    (`from app.x.models.y import Z`, `from app.x.models import y`,
    `import app.x.models.y`). A context's sub-package counts the same:
    `app.platform.organisation.models.dealership` (KAN-635, ADR-163)."""

    found: set[str] = set()

    def internals_at(parts: list[str]) -> int | None:
        """The index of the `models`/`services` segment of an `app.<context>…` path, or None."""
        if len(parts) < 3 or parts[0] != "app" or parts[1] not in contexts:
            return None
        return next((i for i in range(2, len(parts)) if parts[i] in _CONTEXT_INTERNALS), None)

    def record(module: str) -> None:
        parts = module.split(".")
        at = internals_at(parts)
        if at is not None and len(parts) > at + 1:
            found.add(".".join(parts[: at + 2]))

    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.ImportFrom):
            if node.level != 0 or node.module is None:
                continue
            parts = node.module.split(".")
            if internals_at(parts) == len(parts) - 1:
                for alias in node.names:
                    record(f"{node.module}.{alias.name}")
            else:
                record(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                record(alias.name)
    return frozenset(found)


def _script_commits(path: Path) -> bool:
    """A `<session>.commit()` anywhere in the file, savepoints aside."""

    tree = _parse(path)
    savepoints = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "begin_nested"
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "commit"):
            continue
        receiver = node.func.value
        if isinstance(receiver, ast.Call) or (isinstance(receiver, ast.Name) and receiver.id in savepoints):
            continue
        return True
    return False


def _scripts_reaching_several_contexts(root: Path, contexts: frozenset[str]) -> dict[str, tuple[frozenset[str], bool]]:
    reaching: dict[str, tuple[frozenset[str], bool]] = {}
    for path in _script_files(root):
        modules = _context_internal_imports(path, contexts)
        if len({module.split(".")[1] for module in modules}) >= 2:
            reaching[str(path.relative_to(root))] = (modules, _script_commits(path))
    return reaching


def _script_reach_problems(root: Path, recorded: dict[str, _ScriptReach], contexts: frozenset[str]) -> list[str]:
    problems: list[str] = []
    found = _scripts_reaching_several_contexts(root, contexts)
    for script in sorted(set(found) - set(recorded)):
        modules, _ = found[script]
        problems.append(
            f"scripts/{script} imports the internals of several contexts ({', '.join(sorted(modules))}) and is "
            "not recorded in _SCRIPTS_REACHING_SEVERAL_CONTEXTS. A script writes one context and reaches the "
            "others through `<context>.public` (ADR-047, CLAUDE.md rules 3 and 12); only the "
            "migration smoke test's two CI fixtures are excepted (ADR-140)."
        )
    for script in sorted(set(recorded) - set(found)):
        problems.append(
            f"scripts/{script} is recorded in _SCRIPTS_REACHING_SEVERAL_CONTEXTS but no longer imports the "
            "internals of several contexts — remove the entry."
        )
    for script in sorted(set(recorded) & set(found)):
        modules, commits = found[script]
        entry = recorded[script]
        if modules != entry.modules:
            added = ", ".join(sorted(modules - entry.modules)) or "none"
            gone = ", ".join(sorted(entry.modules - modules)) or "none"
            problems.append(
                f"scripts/{script} no longer imports exactly what _SCRIPTS_REACHING_SEVERAL_CONTEXTS records "
                f"(added: {added}; gone: {gone}). A changed reach is a visible edit here, with its reason."
            )
        if commits != entry.commits:
            problems.append(
                f"scripts/{script} {'now' if commits else 'no longer'} commits, but "
                f"_SCRIPTS_REACHING_SEVERAL_CONTEXTS records it as {'not committing' if commits else 'committing'} "
                "— classify it again."
            )
    return problems


def test_no_other_script_reaches_the_internals_of_several_contexts() -> None:
    """KAN-106: every script importing two or more contexts' `models` or
    `services` is named here with exactly what it imports (ADR-140)."""

    problems = _script_reach_problems(_SCRIPTS_ROOT, _SCRIPTS_REACHING_SEVERAL_CONTEXTS, _CONTEXTS)
    assert not problems, "ADR-047 / ADR-140 in scripts/:\n" + "\n".join(problems)


# --- self-tests for the scripts/ guard -----------------------------------

_SCRIPT_FIXTURE_CONTEXTS = frozenset({"stock", "sales"})
_SCRIPT_FIXTURE = {
    "one.py": (
        '"""A CI fixture, recorded by name."""\n'
        "from app.stock.models.item import Item\n"
        "from app.sales.services import numbering\n\n"
        "def run(db):\n    db.add(Item())\n    db.commit()\n"
    ),
    "two.py": '"""Reads only."""\nfrom app.sales.models.contract import Contract\n\ndef run(db):\n    return db.get(Contract, 1)\n',
}
_SCRIPT_FIXTURE_RECORDED = {
    "one.py": _ScriptReach(
        frozenset({"app.stock.models.item", "app.sales.services.numbering"}), commits=True, reason="fixture"
    ),
}


def _write_scripts(root: Path, files: dict[str, str]) -> Path:
    scripts = root / "scripts"
    scripts.mkdir()
    for name, source in files.items():
        (scripts / name).write_text(source)
    return scripts


def test_self_test_a_well_formed_scripts_tree_passes(tmp_path: Path) -> None:
    scripts = _write_scripts(tmp_path, _SCRIPT_FIXTURE)
    assert _script_reach_problems(scripts, _SCRIPT_FIXTURE_RECORDED, _SCRIPT_FIXTURE_CONTEXTS) == []


def test_self_test_an_unrecorded_script_reaching_two_contexts_fails(tmp_path: Path) -> None:
    files = dict(_SCRIPT_FIXTURE)
    files["two.py"] = _replace(
        files["two.py"], "from app.sales.models.contract import Contract\n",
        "from app.sales.models.contract import Contract\nimport app.stock.services.item\n",
    )
    scripts = _write_scripts(tmp_path, files)
    problems = _script_reach_problems(scripts, _SCRIPT_FIXTURE_RECORDED, _SCRIPT_FIXTURE_CONTEXTS)
    assert len(problems) == 1 and "scripts/two.py" in problems[0] and "not recorded" in problems[0], problems


def test_self_test_a_recorded_script_with_a_widened_reach_fails(tmp_path: Path) -> None:
    files = dict(_SCRIPT_FIXTURE)
    files["one.py"] += "from app.stock.services import pricing\n"
    scripts = _write_scripts(tmp_path, files)
    problems = _script_reach_problems(scripts, _SCRIPT_FIXTURE_RECORDED, _SCRIPT_FIXTURE_CONTEXTS)
    assert len(problems) == 1 and "added: app.stock.services.pricing" in problems[0], problems


def test_self_test_a_recorded_script_that_stops_reaching_two_contexts_fails(tmp_path: Path) -> None:
    files = dict(_SCRIPT_FIXTURE)
    files["one.py"] = _replace(files["one.py"], "from app.sales.services import numbering\n", "")
    scripts = _write_scripts(tmp_path, files)
    problems = _script_reach_problems(scripts, _SCRIPT_FIXTURE_RECORDED, _SCRIPT_FIXTURE_CONTEXTS)
    assert len(problems) == 1 and "no longer imports the internals of several contexts" in problems[0], problems


def test_self_test_a_recorded_script_whose_commit_changes_fails(tmp_path: Path) -> None:
    files = dict(_SCRIPT_FIXTURE)
    files["one.py"] = _replace(files["one.py"], "    db.commit()\n", "    db.flush()\n")
    scripts = _write_scripts(tmp_path, files)
    problems = _script_reach_problems(scripts, _SCRIPT_FIXTURE_RECORDED, _SCRIPT_FIXTURE_CONTEXTS)
    assert len(problems) == 1 and "no longer commits" in problems[0], problems


def test_self_test_a_savepoint_commit_in_a_script_is_not_a_commit(tmp_path: Path) -> None:
    files = dict(_SCRIPT_FIXTURE)
    files["one.py"] = _replace(files["one.py"], "    db.commit()\n", "    db.begin_nested().commit()\n")
    scripts = _write_scripts(tmp_path, files)
    assert not _script_commits(scripts / "one.py")


def test_self_test_a_function_level_import_is_seen(tmp_path: Path) -> None:
    files = dict(_SCRIPT_FIXTURE)
    files["two.py"] = _replace(
        files["two.py"], "def run(db):\n", "def run(db):\n    from app.stock.models import item\n"
    )
    scripts = _write_scripts(tmp_path, files)
    assert _context_internal_imports(scripts / "two.py", _SCRIPT_FIXTURE_CONTEXTS) == {
        "app.sales.models.contract",
        "app.stock.models.item",
    }


def test_self_test_a_sub_package_import_is_seen(tmp_path: Path) -> None:
    # KAN-635 (ADR-163): platform's code lives in sub-packages; an import of
    # their internals counts by every spelling, as a flat context's does.
    files = dict(_SCRIPT_FIXTURE)
    files["two.py"] = _replace(
        files["two.py"],
        "def run(db):\n",
        "def run(db):\n"
        "    from app.stock.organisation.models.dealership import Dealership\n"
        "    from app.stock.reference.services import mailer\n"
        "    import app.stock.organisation.services.location\n"
        "    from app.stock.organisation import public_helpers\n",
    )
    scripts = _write_scripts(tmp_path, files)
    assert _context_internal_imports(scripts / "two.py", _SCRIPT_FIXTURE_CONTEXTS) == {
        "app.sales.models.contract",
        "app.stock.organisation.models.dealership",
        "app.stock.organisation.services.location",
        "app.stock.reference.services.mailer",
    }
