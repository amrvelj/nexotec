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

from app.aftersales.public import (
    oldest_due_date_label_age_seconds,
    oldest_order_label_age_seconds,
    oldest_package_label_age_seconds,
)
from app.checklist_registry import register_checklist_contributions
from app.consumer_registry import register_consumers
from app.contact.public import (
    oldest_advisor_label_age_seconds,
    oldest_vehicle_party_label_age_seconds,
)
from app.core.daily_scheduler import run_due_daily_jobs
from app.core.deployment_environment import require_valid_deployment_environment
from app.core.due_work import dead_due_work_count, oldest_due_lag_seconds, record_worker_heartbeat, run_due_work
from app.core.heap_freeze import freeze_start_up_heap
from app.core.observability import (
    configure_logging,
    configure_sentry,
    configure_tracing,
    record_consumer_lag_seconds,
    record_dead_letter_count,
    record_due_work_dead_count,
    record_due_work_lag_seconds,
    record_label_age_seconds,
    record_outbox_lag_seconds,
)
from app.core.outbox import consumer_lag_seconds, dead_letter_count, oldest_pending_age_seconds
from app.core.outbox_transport import InProcessTransport
from app.core.outbox_worker import poll_once
from app.core.reconciliation_gauges import record_reconciliation_gauges
from app.daily_job_registry import register_daily_jobs
from app.db import SessionLocal
from app.due_handler_registry import register_due_handlers
from app.export_registry import register_exporters
from app.integration.public import (
    oldest_dealership_label_age_seconds,
    oldest_location_label_age_seconds,
    register_mail_grant_revokers,
)
from app.inventory.consumers import (
    send_due_marketplace_feeds,
)
from app.inventory.public import (
    oldest_configuration_label_age_seconds,
    oldest_stock_location_label_age_seconds,
    oldest_supplier_label_age_seconds,
)
from app.message_type_registry import register_message_types
from app.ownership_registry import register_ownership_providers
from app.parts import public as parts_public
from app.planned_people_registry import register_planned_people_reader
from app.planning.public import oldest_location_label_age_seconds as oldest_planning_location_label_age_seconds
from app.planning.public import (
    oldest_person_label_age_seconds,
)
from app.platform.public import oldest_agreement_contact_label_age_seconds
from app.sales.public import (
    oldest_contact_label_age_seconds,
    oldest_owner_label_age_seconds,
)
from app.setting_registry import register_settings
from app.status_registry import register_status_providers
from app.valuation.public import oldest_valuation_configuration_label_age_seconds
from app.worktime import public as worktime_public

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
    """Every context's consumers, composed in `app/consumer_registry.py` (KAN-1083, ADR-333), and
    the CI smoke test's probe when its variable is set."""

    register_consumers(transport)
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
    # KAN-1592 (ADR-427): the beat other code reads (Nexotec's status page), committed at once.
    record_worker_heartbeat(db)
    db.commit()
    due_lag = oldest_due_lag_seconds(db)
    due_dead = dead_due_work_count(db)
    record_due_work_lag_seconds(due_lag)
    record_due_work_dead_count(due_dead)

    lag = oldest_pending_age_seconds(db)
    dead = dead_letter_count(db)
    record_outbox_lag_seconds(lag)
    record_dead_letter_count(dead)

    consumer_lags: dict[str, float | None] = {}
    for consumer_name in sorted(transport.registered_consumer_names()):
        consumer_lag = consumer_lag_seconds(db, consumer_name=consumer_name)
        consumer_lags[consumer_name] = consumer_lag
        record_consumer_lag_seconds(consumer_name, consumer_lag)

    reconciliation_age = record_reconciliation_gauges(db)  # and the drift count (KAN-828), the previous key (KAN-1163)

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
    dealership_label_age = oldest_dealership_label_age_seconds(db)
    record_label_age_seconds("integration.dealership", dealership_label_age)
    planning_person_label_age = oldest_person_label_age_seconds(db)
    record_label_age_seconds("planning.person", planning_person_label_age)
    planning_location_label_age = oldest_planning_location_label_age_seconds(db)
    record_label_age_seconds("planning.location", planning_location_label_age)
    order_label_age = oldest_order_label_age_seconds(db)
    record_label_age_seconds("aftersales.order", order_label_age)
    package_label_age = oldest_package_label_age_seconds(db)
    record_label_age_seconds("aftersales.package", package_label_age)
    due_date_label_age = oldest_due_date_label_age_seconds(db)
    record_label_age_seconds("aftersales.due_date", due_date_label_age)
    agreement_label_age = oldest_agreement_contact_label_age_seconds(db)
    record_label_age_seconds("platform.labour_rate_agreement", agreement_label_age)
    record_label_age_seconds("parts.supplier", parts_public.oldest_supplier_label_age_seconds(db))
    record_label_age_seconds("parts.location", parts_public.oldest_location_label_age_seconds(db))
    valuation_configuration_label_age = oldest_valuation_configuration_label_age_seconds(db)
    record_label_age_seconds("valuation.configuration", valuation_configuration_label_age)
    worktime_person_label_age = worktime_public.oldest_person_label_age_seconds(db)
    record_label_age_seconds("worktime.person", worktime_person_label_age)
    worktime_break_location_label_age = worktime_public.oldest_break_location_label_age_seconds(db)
    record_label_age_seconds("worktime.break_location", worktime_break_location_label_age)

    logger.info(
        "outbox heartbeat",
        extra={
            "oldestPendingAgeSeconds": lag,
            "deadLetterCount": dead,
            "dueWorkLagSeconds": due_lag,
            "dueWorkDeadCount": due_dead,
            "consumerLagSeconds": consumer_lags,
            "reconciliationAgeSeconds": reconciliation_age,
            "vehiclePartyLabelAgeSeconds": vehicle_party_label_age,
            "advisorLabelAgeSeconds": advisor_label_age,
            "ownerLabelAgeSeconds": owner_label_age,
            "salesContactLabelAgeSeconds": contact_label_age,
            "configurationLabelAgeSeconds": configuration_label_age,
            "connectionLocationLabelAgeSeconds": location_label_age,
            "connectionDealershipLabelAgeSeconds": dealership_label_age,
            "planningPersonLabelAgeSeconds": planning_person_label_age,
            "planningLocationLabelAgeSeconds": planning_location_label_age,
            "workshopOrderLabelAgeSeconds": order_label_age,
            "servicePackageLabelAgeSeconds": package_label_age,
            "dueDateLabelAgeSeconds": due_date_label_age,
            "labourRateAgreementLabelAgeSeconds": agreement_label_age,
            "valuationConfigurationLabelAgeSeconds": valuation_configuration_label_age,
            "worktimePersonLabelAgeSeconds": worktime_person_label_age,
            "worktimeBreakLocationLabelAgeSeconds": worktime_break_location_label_age,
        },
    )


def _run_due_work() -> None:
    """KAN-1592 (ADR-427): one pass over the due rows. A failing row is the harness's to retry;
    anything the pass itself raises (the database gone) is logged and never stops the loop."""

    try:
        due = run_due_work(SessionLocal)
    except Exception:
        logger.exception("due work pass failed")
        return
    if due.done or due.retried or due.dead:
        logger.info("due work", extra={"done": len(due.done), "retried": len(due.retried), "dead": len(due.dead)})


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
    # KAN-1873: whom planning plans, for whatever tells of an absence.
    register_planned_people_reader()
    # KAN-1921 (ADR-427): every context's due handler; the web app registers the same for the drain.
    register_due_handlers()


def run(*, max_iterations: int | None = None) -> None:
    transport = InProcessTransport(SessionLocal)
    register_handlers(transport)
    register_process_registries()
    register_daily_jobs()
    # KAN-215 (ADR-118): the mailbox providers' revokers end a revoked grant
    # at Google / drop its token; platform's consumer runs them, here only.
    register_mail_grant_revokers(SessionLocal)
    # KAN-1226: start-up is over; its objects stay out of every full collection.
    freeze_start_up_heap()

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
        _run_due_work()  # KAN-1592 (ADR-427): work that fell due at a moment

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
