"""What the technician's phone reads and sends (KAN-814; P1, P2; decision 7).

**No price anywhere** (decision 7, check 25): these schemas carry times,
names and states only — no amount, rate, price or VAT. The technician's role
reads no other Aftersales schema, and
`tests/aftersales/test_kan814_clock.py::test_check_25_the_technicians_own_routes_carry_no_money`
walks every response of his routes and fails on a monetary field; every other
route he reaches, `tests/architecture/test_technician_reads_no_money.py` (KAN-869).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import AwareDatetime, Field

from app.aftersales.models.service_clock import REASON_LENGTH, ClockStopCause
from app.aftersales.models.service_order import JobAnswerState, PositionKind, PositionState, ServiceOrderState
from app.aftersales.schemas.service_order import LabourTimeRead
from app.core.schemas import CamelModel


class ClockRead(CamelModel):
    """One clock entry, named so the phone can say which one it is (ruling 28)."""

    id: uuid.UUID
    service_order_id: uuid.UUID
    order_number: str
    job_id: uuid.UUID
    job_name: str
    # KAN-1104: n of an addition job «Ergänzung n» (ADR-332), else null; the phone composes
    # «Ergänzung n: <jobName>» in the user's language. The job keeps its plain name.
    job_addition_number: int | None
    position_id: uuid.UUID
    position_text: str
    user_id: uuid.UUID
    user_label: str
    started_at: dt.datetime
    stopped_at: dt.datetime | None
    stop_cause: ClockStopCause | None
    # Real time, in minutes (section 3.3: clocks show hours and minutes whatever the unit).
    clocked_minutes: Decimal
    # Ruling 46: clocked × the factor of his technician type when it started.
    counted_minutes: Decimal


class ClockCorrection(CamelModel):
    """A correction of a stopped clock (decision 81, checks 30 and 31): the times the screen
    showed (a clock corrected meanwhile is refused, 409 `service_order_clock_changed`), the new
    times and, at the desk always, on the phone when the time gets longer, a reason. Every
    time carries its zone (a time without one is a 422); the shown times are compared to
    the millisecond, so a browser's `Date` may send them back."""

    expected_started_at: AwareDatetime
    expected_stopped_at: AwareDatetime
    started_at: AwareDatetime
    stopped_at: AwareDatetime
    reason: str | None = Field(default=None, max_length=REASON_LENGTH)


class PositionDoneFor(CamelModel):
    """«Erledigt für» at the desk (KAN-1005; ruling 211, check 50): the technician it is done
    for, as if he had tapped it, and why. `confirmWhileClocked` answers the question asked when
    somebody else is still clocked on the position (check 28)."""

    user_id: uuid.UUID
    reason: str = Field(min_length=1, max_length=REASON_LENGTH)
    confirm_while_clocked: bool = False


class ClockAdded(CamelModel):
    """«Zeit nachtragen» at the desk (KAN-1005; ruling 211, check 51): worked time for a
    technician who did not clock, on a labour position of the order — start, end (each with its
    zone) and why."""

    position_id: uuid.UUID
    user_id: uuid.UUID
    started_at: AwareDatetime
    stopped_at: AwareDatetime
    reason: str = Field(min_length=1, max_length=REASON_LENGTH)


class ClockCorrectionRead(CamelModel):
    """One correction as it was made: the old value, the name and the time stay (check 31)."""

    id: uuid.UUID
    old_started_at: dt.datetime
    old_stopped_at: dt.datetime
    new_started_at: dt.datetime
    new_stopped_at: dt.datetime
    reason: str | None
    by_desk: bool
    corrected_by_label: str
    corrected_at: dt.datetime


class CorrectedClockRead(ClockRead):
    """A clock with its corrections, oldest first — the phone after «korrigieren», and the
    desk's «Arbeit & Zeit»."""

    corrections: list[ClockCorrectionRead]


class OrderClockRead(CorrectedClockRead):
    """The desk's clock (D3 «Arbeit & Zeit», KAN-814 part 4c): a corrected clock with the counted-time
    factor taken at its start (ruling 46; none → counted = clocked), shown as «zählt 50 %». The desk's
    only: the technician's routes answer `ClockRead`/`CorrectedClockRead`, whose every Decimal is a
    time (check 25's walk)."""

    counted_time_factor: Decimal | None
    # KAN-1005 (ruling 211, check 51): worked time the desk added for him — who recorded it (the
    # name as it stood), when and why. Null on a clock he ran himself.
    recorded_by_label: str | None = None
    recorded_at: dt.datetime | None = None
    recorded_reason: str | None = None


class ClockedPersonRead(CamelModel):
    user_id: uuid.UUID
    label: str
    started_at: dt.datetime


class WorkshopArticleRead(CamelModel):
    """KAN-964 PR-7 (P7, check 124): an article line's part on the phone — our number, its name and
    the unit of its quantity. Never a price or a cost (checks 25, 152). Its state and place come
    with AS2-03 and AS2-04."""

    number: str
    name: str
    unit: str


class WorkshopPositionRead(CamelModel):
    id: uuid.UUID
    sort_index: int
    kind: PositionKind
    state: PositionState
    text: str
    # The offered time as typed, and in hours — never its price.
    time: LabourTimeRead | None
    check_needed: bool
    done_at: dt.datetime | None
    done_by_label: str | None
    # Who works on it now.
    clocked_now: list[ClockedPersonRead]
    # Everybody's clocks on it (a running one to now), in minutes: real time and counted
    # time (ruling 46) — P2's «gestempelt» and «angerechnet» (KAN-814 part 4b). Never a price.
    clocked_minutes: Decimal
    counted_minutes: Decimal
    # KAN-964 PR-7 (P7, check 124): an article line's part and its quantity in the article's unit;
    # null for labour and text. No price.
    article: WorkshopArticleRead | None = None
    quantity: Decimal | None = None


class WorkshopFailedCheckRead(CamelModel):
    """KAN-888: the order's quality check while it failed and the fail is still open (decision 58:
    «the people who worked on it see the note»; Anto, option A) — the note in full, who and when.
    Never a price."""

    note: str
    checked_by_label: str
    checked_at: dt.datetime


class WorkshopJobRead(CamelModel):
    """P2, a job on the phone: the order, the car, the job's positions and his clocks on it."""

    service_order_id: uuid.UUID
    order_number: str
    # The order's version: «done» and «open again» send it as If-Match.
    order_version: int
    order_state: ServiceOrderState
    # KAN-862 (ADR-242): null while the car has no VIN; `vehicleLabel` leads with its plate (KAN-942).
    vehicle_id: uuid.UUID | None
    vehicle_label: str
    # KAN-942: the VIN, no part of the car's name; null while the car has none.
    vehicle_vin: str | None = None
    # The car's current plate in the caller's group's register, from `GET /technician/jobs/{id}`
    # in the house or not (ADR-361); null without one, and on the answers of start, stop and «done».
    plate: str | None = None
    car_here: bool
    job_id: uuid.UUID
    job_name: str
    # KAN-1104: n of an addition job «Ergänzung n» (ADR-332), else null; the phone composes
    # «Ergänzung n: <jobName>» in the user's language. The job keeps its plain name.
    job_addition_number: int | None
    answer_state: JobAnswerState
    stopped: bool
    positions: list[WorkshopPositionRead]
    # His clocks on this job, oldest first.
    my_clocks: list[ClockRead]
    # His running clock, wherever it runs.
    my_running_clock: ClockRead | None
    # KAN-888: the order's latest check while it failed and the fail is still open — the desk's
    # «Kontrolle nicht bestanden» (KAN-891): the note in full, who and when; else null.
    failed_check: WorkshopFailedCheckRead | None


class ClockStarted(CamelModel):
    job: WorkshopJobRead
    clock: ClockRead
    # His clock on another position that this start stopped (ruling 28, check 27).
    stopped_clock: ClockRead | None


class ClockStopped(CamelModel):
    job: WorkshopJobRead
    clock: ClockRead


class PositionDone(CamelModel):
    """«Fertig» (decision 56). `confirmWhileClocked` answers the question asked when a
    colleague is still clocked on the position (check 28)."""

    confirm_while_clocked: bool = False


class PositionDoneRead(CamelModel):
    job: WorkshopJobRead
    # The colleagues whose clocks «done» ended.
    colleagues_ended: list[ClockedPersonRead]


class PlannedSlotRead(CamelModel):
    """One of his work bookings of today on the job, as Aftersales' projection holds it."""

    starts_at: dt.datetime
    ends_at: dt.datetime
    workplace_label: str | None


class WorkshopJobCardRead(CamelModel):
    """A card of P1 or of the search: the job, its order and car, his plan of today. The car's
    current plate in the caller's group's register, in the house or not (ADR-361)."""

    job_id: uuid.UUID
    job_name: str
    # KAN-1104: n of an addition job «Ergänzung n» (ADR-332), else null; the phone composes
    # «Ergänzung n: <jobName>» in the user's language. The job keeps its plain name.
    job_addition_number: int | None
    service_order_id: uuid.UUID
    order_number: str
    order_state: ServiceOrderState
    # KAN-862 (ADR-242): null while the car has no VIN; `vehicleLabel` leads with its plate (KAN-942).
    vehicle_id: uuid.UUID | None
    vehicle_label: str
    plate: str | None
    car_here: bool
    answer_state: JobAnswerState
    stopped: bool
    # His work bookings of today on this job, earliest first (none on the search).
    planned: list[PlannedSlotRead]
    my_clock_running_since: dt.datetime | None
    labour_open: int
    labour_done: int


class MyDayRead(CamelModel):
    """P1 «Meine Arbeiten»: his running clock, wherever it runs, and his jobs of today."""

    running_clock: ClockRead | None
    jobs: list[WorkshopJobCardRead]
