"""The platform context's outbox consumers (KAN-216). They run wherever the
outbox worker (`python -m app.worker`) runs — not on staging (ADR-081), so
staging delivers the inbox but never a push. `app/consumer_registry.py`
(KAN-1083) lists them:

- `platform.notification.delivered` -> `platform.web_push_on_notification`
  (`handle_notification_delivered_message`): the notification's title and
  link to the user's live push subscriptions, when the family's push
  channel is on and the notification is still unread.
- `platform.notification_digest.released` -> `platform.web_push_on_digest`
  (`handle_digest_released_message`): one pointer to the inbox for the
  day's digest, when any of its families pushes.
- `platform.connected_account.revoked` ->
  `platform.connected_account_provider_revocation`
  (`handle_connected_account_revoked_message`, KAN-412): the provider's
  registered revoker ends the grant at the provider; a refusal raises, so
  the outbox redelivers and finally dead-letters.

- `platform.data_export.requested` has no consumer here since KAN-738: the
  export is produced by the web service, which holds the object store's disk
  (`services/data_export_runner.py`, ADR-081 as amended).

- `integration.connection.expiry_approaching` ->
  `platform.administration_notification_on_connection_expiry`
  (`handle_connection_expiry_approaching_message`, KAN-222, FR-A-22): one
  `administration.integration_expiring` notification to each active manager
  of the Betrieb. Integration states the fact and calls nothing here
  (ADR-047); the inbox rows commit with the processed-event row, so a
  redelivery raises nothing twice.

- `inventory.stock_item.ageing_threshold_crossed` ->
  `platform.administration_notification_on_stock_ageing`
  (`handle_stock_ageing_threshold_crossed_message`, KAN-926, FR-I-14): one
  `administration.stock_ageing` notification to each active manager of the
  Betrieb, linking to the car. Stock states the fact once per threshold and
  never calls `notify` (ADR-172).

- `aftersales.service_order_job.stopped` ->
  `platform.assignment_notification_on_workshop_job_stopped`
  (`handle_service_order_job_stopped_message`, KAN-861, ruling 48): one
  `assignment.workshop_job_stopped` notification to each person whose clock
  the stop ended, linking to the job on the technician's phone (KAN-814 part 4b). Aftersales states the fact in the
  stop's own transaction and never calls `notify` (ADR-047; the pattern is
  ADR-172); the inbox rows commit with the processed-event row.

- `aftersales.service_order_position.done` ->
  `platform.assignment_notification_on_workshop_position_done`
  (`handle_service_order_position_done_message`, KAN-814, decision 56): one
  `assignment.workshop_position_done` notification to each person whose
  clock the «done» ended, except the one who marked it, linking to the job on the phone.
  Aftersales states the fact in the «done»'s own transaction (ADR-172).
- `aftersales.service_order_clock.corrected` ->
  `platform.assignment_notification_on_workshop_clock_corrected`
  (`handle_service_order_clock_corrected_message`, KAN-814 part 3b, decision
  81): one `assignment.workshop_clock_corrected` notification to the person
  whose clock it was, when somebody else corrected it (the desk), linking to
  the job on the phone — not for his own correction, not when he no longer works in the
  Betrieb. Aftersales states the fact in the correction's own transaction.
- KAN-1005 (ruling 211): the same consumer tells the technician a position was marked done
  for him at the desk (`recordedBy` set and not him): `assignment.workshop_position_done_for`.
- `aftersales.service_order_clock.added` ->
  `platform.assignment_notification_on_workshop_clock_added`
  (`handle_service_order_clock_added_message`, KAN-1005, ruling 211): one
  `assignment.workshop_clock_added` notification to the person the desk added worked time
  for, linking to the job on the phone — not when he recorded it himself, not when he no
  longer works in the Betrieb.
- `aftersales.service_order_quality_check.failed` ->
  `platform.assignment_notification_on_quality_check_failed`
  (`handle_quality_check_failed_message`, KAN-815, decision 58): one
  `assignment.workshop_quality_check_failed` notification, with the note, to
  each person who clocked on the order and still works in the Betrieb, linking
  to the job of his latest clock there, on his phone (`jobs`, KAN-814 part 4b).
  Aftersales states the fact in the check's own transaction.
- `aftersales.service_order_booking_release.decided` ->
  `platform.assignment_notification_on_bookings_released`
  (`handle_service_order_booking_release_decided_message`, KAN-866, decision
  18, check 20): one `assignment.workshop_bookings_released` notification to
  the order's responsible advisor when a decline, a delete or a stop of a job
  released its planner bookings — not when the advisor made the change, not
  for a cancellation or a no-show, and not to an advisor who no longer works
  in the Betrieb. The inbox row commits with the processed-event row.

- `worktime.absence.requested`, `.approved`, `.changed`, `.cancelled` ->
  `platform.absence_notification_on_{requested,approved,changed,cancelled}`
  (`handle_absence_message`, KAN-1873, FR-Z-15 to FR-Z-19): a request, and an absence that needed
  none, to who decides for the person (`list_superiors_of`); the decision, and what somebody else
  entered, changed or cancelled, to the person. The fact's `occasion` says which; any other tells
  nobody. No notification names the category (Z-RULE-4).
- `worktime.day.corrected` -> `platform.assignment_notification_on_worktime_corrected`
  (`handle_worktime_day_corrected_message`, KAN-1876, Z-RULE-1): one `assignment.worktime_corrected`
  notification to the person whose working time somebody else wrote by hand, or a break of it marked
  (KAN-1878), linking to that day in «Zeit».

A push is a pointer, never the record (FR-A-50), and never an e-mail
(D-A-40).
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.platform.identity.models.notification import Notification, NotificationFamily
from app.platform.identity.services import (
    connected_account,
    identity_refs,
    notification_catalogue,
    notifications,
    push_subscriptions,
    user_reads,
)
from app.platform.identity.services.notification_catalogue import NotificationEventCode
from app.platform.reference.services.web_push import PushMessage


def handle_notification_delivered_message(db: Session, message: OutboxMessage) -> None:
    notification = db.get(Notification, uuid.UUID(message.payload["notificationId"]))
    if notification is None or notification.read_at is not None:
        # Purged, or already read on another device: nothing to point at.
        return
    event = notifications.catalogue_event(db, notification.event_code)
    if not notifications.effective_preference(db, user_id=notification.user_id, event=event).push:
        return
    language = notifications.ui_language_of(db, notification.user_id)
    push_subscriptions.push_to_user(
        db,
        user_id=notification.user_id,
        message=PushMessage(
            title=notification_catalogue.push_title(notification.event_code, language), link=notification.link
        ),
    )


def handle_digest_released_message(db: Session, message: OutboxMessage) -> None:
    user_id = uuid.UUID(message.payload["userId"])
    families = [NotificationFamily(value) for value in message.payload["families"]]
    if not any(notifications.family_push_enabled(db, user_id=user_id, family=family) for family in families):
        return
    language = notifications.ui_language_of(db, user_id)
    push_subscriptions.push_to_user(
        db,
        user_id=user_id,
        message=PushMessage(
            title=notification_catalogue.digest_push_title(language), link=notification_catalogue.INBOX_LINK
        ),
    )


def handle_connected_account_revoked_message(db: Session, message: OutboxMessage) -> None:
    """The revoke committed; now the provider (KAN-412). The payload names
    the grant; its reference is read from the row by its own service. A
    revoker's exception is left to propagate — that is the retry."""

    connected_account.end_at_provider(db, account_id=uuid.UUID(message.payload["connectedAccountId"]))


def handle_connection_expiry_approaching_message(db: Session, message: OutboxMessage) -> None:
    """KAN-222: integration's fact that a connection expires in T-30/14/7
    days becomes the managers' `administration` notification. The payload is
    trusted for ids, the provider's code and name and the threshold only."""

    dealership_id = uuid.UUID(message.payload["dealershipId"])
    if message.tenant_id is not None and message.tenant_id != dealership_id:
        raise ValueError(f"{message.event_type} message {message.id} names two businesses.")
    connection_id = uuid.UUID(message.payload["connectionId"])
    for user_id in user_reads.list_dealer_manager_ids(db, dealership_id=dealership_id):
        notifications.notify(
            db,
            NotificationEventCode.INTEGRATION_EXPIRING,
            user_id=user_id,
            subject=notifications.NotificationSubject(
                type="integration_connection", id=connection_id, link="/administration/advanced/integrations"
            ),
            dealership_id=dealership_id,
            params={
                "days": int(message.payload["thresholdDays"]),
                # A message written before the name joined the payload names the code.
                "provider": str(message.payload.get("providerName") or message.payload["providerCode"])[:64],
            },
        )


def handle_stock_ageing_threshold_crossed_message(db: Session, message: OutboxMessage) -> None:
    """KAN-926 (FR-I-14; Anto, 2026-12-11): Stock's fact that a car in stock
    reached one of its Betrieb's ageing thresholds becomes the managers'
    `administration` notification, opening the car. The payload is trusted for
    the car's id, number and name, and the two day counts only."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    stock_item_id = uuid.UUID(payload["stockItemId"])
    for user_id in user_reads.list_dealer_manager_ids(db, dealership_id=dealership_id):
        notifications.notify(
            db,
            NotificationEventCode.STOCK_AGEING,
            user_id=user_id,
            subject=notifications.NotificationSubject(
                type="stock_item", id=stock_item_id, link=f"/stock/{stock_item_id}"
            ),
            dealership_id=dealership_id,
            params={
                # The car's name, cut to the parameter bound (FR-A-50: the push carries the title only).
                "vehicle": _bounded(str(payload["vehicleLabel"])),
                "stockNumber": str(payload["stockNumber"])[:64],
                "days": int(payload["daysInStock"]),
                "threshold": int(payload["thresholdDays"]),
            },
        )


def _workshop_job_link(payload: dict) -> str:
    """KAN-814 part 4b: a notification to the people who clocked on a job opens the job on the
    technician's phone (P2), the screen a technician-only user can open — never the desk's order
    page. The SPA route is `/workshop/jobs/{jobId}`; every workshop fact names its job."""

    return f"/workshop/jobs/{uuid.UUID(str(payload['jobId']))}"


def _job_addition_number(payload: dict) -> dict[str, int]:
    """KAN-1121 (ADR-345): an addition job's n travels beside its plain name, and the SPA words
    «Ergänzung n: <name>» in the reader's language. Absent on any other job, and on a fact
    stated before the key existed: such a notification reads its plain name, as before."""

    number = payload.get("jobAdditionNumber")
    return {"jobAdditionNumber": int(number)} if number is not None else {}


def handle_service_order_job_stopped_message(db: Session, message: OutboxMessage) -> None:
    """KAN-861 (ruling 48): Aftersales' fact that the customer stopped a job
    whose clocks ran becomes each clocked person's `assignment` notification —
    stop working on it. The payload is trusted for ids, the order number and
    the job's name only; a person who no longer works in the Betrieb (left,
    deactivated) is not told, and a person named twice is told once."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    people = list(dict.fromkeys(uuid.UUID(value) for value in message.payload.get("people") or []))
    if not people:
        return
    acting = {user.id for user in user_reads.list_active_users_acting_in(db, dealership_id=dealership_id)}
    order_id = uuid.UUID(message.payload["serviceOrderId"])
    params = {
        "orderNumber": str(message.payload["orderNumber"])[:64],
        # The job's name as the desk typed it, cut to the parameter bound (FR-A-50: the
        # push carries the title only, never this text).
        "jobName": str(message.payload["jobName"])[:64],
        **_job_addition_number(message.payload),
    }
    for user_id in people:
        if user_id not in acting:
            continue
        notifications.notify(
            db,
            NotificationEventCode.WORKSHOP_JOB_STOPPED,
            user_id=user_id,
            subject=notifications.NotificationSubject(
                type="service_order", id=order_id, link=_workshop_job_link(message.payload)
            ),
            dealership_id=dealership_id,
            params=params,
        )


def handle_service_order_position_done_message(db: Session, message: OutboxMessage) -> None:
    """KAN-814 part 2a (decision 56, criterion 5): Aftersales' fact that a labour
    position was marked done becomes an `assignment` notification to each person
    whose running clock the «done» ended — except the one who marked it, who knows.
    The payload is trusted for ids, the order number, the job's name and the
    position's text only; a person who no longer works in the Betrieb is not told,
    and a person named twice is told once."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    done_by = message.payload.get("doneBy")
    recorded_by = message.payload.get("recordedBy")
    # KAN-1005 (ruling 211): «done for» him at the desk — the technician is told, unless he
    # recorded it himself.
    done_for = done_by is not None and recorded_by is not None and recorded_by != done_by
    people = [
        person
        for person in dict.fromkeys(uuid.UUID(value) for value in message.payload.get("people") or [])
        if done_by is None or person != uuid.UUID(done_by)
    ]
    if not people and not done_for:
        return
    acting = {user.id for user in user_reads.list_active_users_acting_in(db, dealership_id=dealership_id)}
    order_id = uuid.UUID(message.payload["serviceOrderId"])
    params = {
        "orderNumber": str(message.payload["orderNumber"])[:64],
        # As typed at the desk, cut to the parameter bound (FR-A-50: the push carries the
        # title only, never these texts).
        "jobName": str(message.payload["jobName"])[:64],
        **_job_addition_number(message.payload),
        "positionText": str(message.payload["positionText"])[:64],
    }
    if done_for and uuid.UUID(done_by) in acting:
        notifications.notify(
            db,
            NotificationEventCode.WORKSHOP_POSITION_DONE_FOR,
            user_id=uuid.UUID(done_by),
            subject=notifications.NotificationSubject(
                type="service_order", id=order_id, link=_workshop_job_link(message.payload)
            ),
            dealership_id=dealership_id,
            params={**params, "recordedBy": str(message.payload.get("recordedByLabel") or "")[:64]},
        )
    for user_id in people:
        if user_id not in acting:
            continue
        notifications.notify(
            db,
            NotificationEventCode.WORKSHOP_POSITION_DONE,
            user_id=user_id,
            subject=notifications.NotificationSubject(
                type="service_order", id=order_id, link=_workshop_job_link(message.payload)
            ),
            dealership_id=dealership_id,
            params=params,
        )


def handle_service_order_clock_corrected_message(db: Session, message: OutboxMessage) -> None:
    """KAN-814 part 3b (decision 81: «the person is told»): Aftersales' fact that a clock was
    corrected becomes an `assignment` notification to the person whose clock it was, when
    somebody else corrected it. The payload is trusted for ids, the order number, the
    position's text and the corrector's name only; his own correction tells nobody, and a
    person who no longer works in the Betrieb is not told."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    person = uuid.UUID(payload["person"])
    if uuid.UUID(payload["correctedBy"]) == person:
        return
    if user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=person) is None:
        return
    order_id = uuid.UUID(payload["serviceOrderId"])
    notifications.notify(
        db,
        NotificationEventCode.WORKSHOP_CLOCK_CORRECTED,
        user_id=person,
        subject=notifications.NotificationSubject(
            type="service_order", id=order_id, link=_workshop_job_link(payload)
        ),
        dealership_id=dealership_id,
        params={
            "orderNumber": str(payload["orderNumber"])[:64],
            # As typed at the desk, cut to the parameter bound (FR-A-50: the push carries the
            # title only, never these texts).
            "positionText": str(payload["positionText"])[:64],
            "correctedBy": str(payload["correctedByLabel"])[:64],
        },
    )


def handle_service_order_clock_added_message(db: Session, message: OutboxMessage) -> None:
    """KAN-1005 (ruling 211: «he is told»): Aftersales' fact that the desk added worked time for
    a person who did not clock becomes an `assignment` notification to him, linking to the job
    on the phone — not when he recorded it himself, not when he no longer works in the Betrieb.
    The payload is trusted for ids, the order number, the position's text and the recorder's
    name only."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    person = uuid.UUID(payload["person"])
    if uuid.UUID(payload["recordedBy"]) == person:
        return
    if user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=person) is None:
        return
    notifications.notify(
        db,
        NotificationEventCode.WORKSHOP_CLOCK_ADDED,
        user_id=person,
        subject=notifications.NotificationSubject(
            type="service_order", id=uuid.UUID(payload["serviceOrderId"]), link=_workshop_job_link(payload)
        ),
        dealership_id=dealership_id,
        params={
            "orderNumber": str(payload["orderNumber"])[:64],
            "positionText": str(payload["positionText"])[:64],
            "recordedBy": str(payload["recordedByLabel"])[:64],
        },
    )


def _bounded(text: str, limit: int = 64) -> str:
    """A free text cut to the notification parameter bound, marked with «…» when cut."""

    return text if len(text) <= limit else text[: limit - 1] + "…"


def handle_quality_check_failed_message(db: Session, message: OutboxMessage) -> None:
    """KAN-815 (decision 58: «the people who worked on it see the note»): Aftersales' fact that
    a quality check failed becomes an `assignment` notification to each person named in
    `people` — everyone who clocked on the order — who still works in the Betrieb. The
    payload is trusted for ids, the order number, the note and the checker's name only.

    KAN-1125 (Anto, 2026-12-15, D1 A): the checker (`checkedBy`) is never told about his own
    check. Only a «Selbstkontrolle» (KAN-1103) puts him in `people` — he clocked on the order —
    and he has just typed the note himself; the others who clocked are told as before. A check
    by somebody else is unchanged (decision 58), and the payload keeps its shape (ADR-202)."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    order_id = uuid.UUID(payload["serviceOrderId"])
    checker = uuid.UUID(payload["checkedBy"])
    for person in dict.fromkeys(uuid.UUID(value) for value in payload["people"]):
        if person == checker:
            continue
        if user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=person) is None:
            continue
        notifications.notify(
            db,
            NotificationEventCode.WORKSHOP_QUALITY_CHECK_FAILED,
            user_id=person,
            subject=notifications.NotificationSubject(
                type="service_order",
                id=order_id,
                # KAN-814 part 4b: the job he clocked on, on his phone — never the desk's order page.
                link=_workshop_job_link({"jobId": payload["jobs"][str(person)]}),
            ),
            dealership_id=dealership_id,
            params={
                "orderNumber": str(payload["orderNumber"])[:64],
                # As typed at the desk, cut to the parameter bound (FR-A-50: the push carries the
                # title only, never these texts); the whole note is on the desk's order page and,
                # while the fail is open, on the phone's job screen the link opens (KAN-888).
                "note": _bounded(str(payload["note"] or "")),
                "checkedBy": str(payload["checkedByLabel"])[:64],
            },
        )


# KAN-866: the causes the advisor is told about (decision 18, check 20). A cancellation and
# a no-show release every booking too, but the advisor is not told of them by this ticket.
_ADVISOR_TOLD = frozenset({"job_declined", "job_deleted", "job_stopped"})


def handle_service_order_booking_release_decided_message(db: Session, message: OutboxMessage) -> None:
    """KAN-866: Aftersales' fact that a change of an order released planner
    bookings becomes the order's responsible advisor's `assignment`
    notification, when a decline, a delete or a stop of a job caused it. The
    payload is trusted for ids, the order number, the cause and the job's name;
    nobody is told about their own change, and an advisor who no longer works
    in the Betrieb (left, deactivated) is not told."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    cause = str(payload.get("cause") or "")
    advisor = payload.get("advisorUserId")
    if cause not in _ADVISOR_TOLD or not advisor:
        return
    advisor_id = uuid.UUID(advisor)
    decided_by = payload.get("decidedBy")
    if decided_by and uuid.UUID(decided_by) == advisor_id:
        return
    if user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=advisor_id) is None:
        return
    order_id = uuid.UUID(payload["serviceOrderId"])
    notifications.notify(
        db,
        NotificationEventCode.WORKSHOP_BOOKINGS_RELEASED,
        user_id=advisor_id,
        subject=notifications.NotificationSubject(
            type="service_order", id=order_id, link=f"/aftersales/orders/{order_id}"
        ),
        dealership_id=dealership_id,
        params={
            "orderNumber": str(payload["orderNumber"])[:64],
            # The job's name as the desk typed it, cut to the parameter bound (FR-A-50: the
            # push carries the title only, never this text).
            "jobName": str(payload.get("jobName") or "")[:64],
            **_job_addition_number(payload),
            # A closed code: the bundle words the body per cause (i18next's context).
            "cause": cause,
            "count": len(payload.get("bookingIds") or []),
        },
    )


def _absence_occasion(payload: dict) -> str:
    """The occasion as the SPA words it: a change that asks for the absence to fall away is a
    cancellation (`cancellation_requested`, `_approved`, `_refused`)."""

    occasion = str(payload["occasion"])
    return occasion.replace("change_", "cancellation_", 1) if payload["changeCancels"] else occasion


def handle_absence_message(db: Session, message: OutboxMessage) -> None:
    """KAN-1873: worktime's fact about an absence becomes the `assignment` notification of who has to
    know: who decides for the person, or the person. Both are looked up now, not when it was stated:
    a request of somebody whose superior has left since reaches the managers. Nobody is told of
    their own act, nor somebody who no longer works in the Betrieb.

    The payload is trusted for ids, the two names, the days and the occasion. It also holds the
    category, which goes no further: a notification is read on a locked phone (Z-RULE-4)."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    occasion = str(payload["occasion"])
    person_id = uuid.UUID(payload["userId"])
    absence_id = uuid.UUID(payload["absenceId"])
    subject = notifications.NotificationSubject(type="absence", id=absence_id, link=f"/time?absence={absence_id}")
    period = payload["period"]
    days = {
        "occasion": _absence_occasion(payload),
        **{key: f"{dt.date.fromisoformat(period[key]):%d.%m.%Y}" for key in ("firstDay", "lastDay")},
        "weekly": period["weekdays"] is not None,
    }

    told: dict[str, Any] = {"subject": subject, "dealership_id": dealership_id}
    if occasion in ("requested", "change_requested", "reported"):
        told["params"] = {**days, "personLabel": _bounded(str(payload["personLabel"]))}
        for superior in identity_refs.list_superiors_of(db, dealership_id=dealership_id, user_id=person_id):
            if occasion == "reported":
                notifications.notify(db, NotificationEventCode.ABSENCE_REPORTED, user_id=superior.id, **told)
            else:
                notifications.notify(db, NotificationEventCode.ABSENCE_REQUESTED, user_id=superior.id, **told)
        return

    if payload["actorId"] is None or uuid.UUID(payload["actorId"]) == person_id:
        return
    if user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=person_id) is None:
        return
    told["params"] = {**days, "actorName": _bounded(str(payload["actorName"]))}
    if occasion in ("approved", "change_approved"):
        notifications.notify(db, NotificationEventCode.ABSENCE_APPROVED, user_id=person_id, **told)
    elif occasion in ("refused", "change_refused"):
        notifications.notify(db, NotificationEventCode.ABSENCE_REFUSED, user_id=person_id, **told)
    elif occasion in ("entered", "changed", "cancelled"):
        notifications.notify(db, NotificationEventCode.ABSENCE_CHANGED, user_id=person_id, **told)


def handle_worktime_day_corrected_message(db: Session, message: OutboxMessage) -> None:
    """KAN-1876 (Z-RULE-1: the person is told): worktime's fact that somebody else wrote a person's working time of
    a day by hand, or said whether they took a break (KAN-1878), becomes an `assignment` notification to that person, unless they no longer work in the
    Betrieb. Worktime states no such fact of what a person writes for themselves. The payload is trusted for ids,
    the day, the kind and the name; it holds neither times, reason nor break, which are read on the day."""

    dealership_id = message.tenant_id
    if dealership_id is None:
        raise ValueError(f"{message.event_type} message {message.id} names no business.")
    payload = message.payload
    person_id = uuid.UUID(payload["userId"])
    if user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=person_id) is None:
        return
    day = dt.date.fromisoformat(payload["day"])
    notifications.notify(
        db,
        NotificationEventCode.WORKTIME_CORRECTED,
        user_id=person_id,
        subject=notifications.NotificationSubject(
            type="break_mark" if payload["presenceId"] is None else "presence",
            id=uuid.UUID(payload["presenceId"] or payload["breakMarkId"]),
            link=f"/time?day={day.isoformat()}",
        ),
        dealership_id=dealership_id,
        params={
            "kind": str(payload["kind"]),
            "day": f"{day:%d.%m.%Y}",
            "actorName": _bounded(str(payload["correctedByName"])),
        },
    )
