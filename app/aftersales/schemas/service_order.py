"""The workshop order's API shapes (KAN-810). camelCase JSON; every decimal
in a request is a decimal string (`DecimalStr`, KAN-827)."""

from __future__ import annotations

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import Field, field_validator

from app.aftersales.models.order_planning import NoShowEnd, NoShowMenuRefusal, OrderBookingKind, OrderBookingStatus
from app.aftersales.models.service_order import (
    AnswerChannel,
    AnswerResult,
    ArticlePriceSource,
    BillingCategory,
    JobAnswerState,
    LabourTimeUnit,
    PositionKind,
    PositionState,
    RateSource,
    ServiceOrderState,
)
from app.aftersales.models.service_stay import ArrivalChannel, DepartureKind, TakerKind, WorkshopStatus
from app.aftersales.models.stay_payment import PaymentMethod
from app.aftersales.schemas.work_needs import HoursToPlanRead, JobNeedsRead, JobNeedsState
from app.core.money import PriceEntry
from app.core.permissions import WORKSHOP_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.planning.public import WarningCode

# --- requests ---------------------------------------------------------------------------


class PlateAssignmentRef(CamelModel):
    """KAN-942: one other car's plate assignment the desk answered about, at the `version` the refusal
    (`details.holders[]`) or `GET /service-orders/known-cars` showed: the If-Match of the row the
    answer changes."""

    plate_id: uuid.UUID
    version: int


class ServiceOrderCreate(CamelModel):
    """D2 «Neuer Auftrag». The invoice recipient defaults to the contact."""

    location_id: uuid.UUID
    contact_id: uuid.UUID
    invoice_recipient_contact_id: uuid.UUID | None = None
    driver_contact_id: uuid.UUID | None = None
    # Required by the rule «the car is identified» (ruling 36), which the service states.
    vehicle_id: uuid.UUID | None = None
    # KAN-862 (ADR-242): or the car before its VIN — a configuration in mode `record` with the plate,
    # made by the configurator's «find the car» step. Never both (422 `service_order_car_twice`).
    vehicle_configuration_id: uuid.UUID | None = None
    # KAN-942: a new car on a plate that is on another car of the group. `plateMoveFrom` names exactly
    # the cars listed (`GET /service-orders/known-cars`, or the 409 `plate_current_on_other_vehicle`):
    # they lose the plate; `plateWechselschildWith` the one car that keeps it as well.
    plate_move_from: list[PlateAssignmentRef] = Field(default_factory=list, max_length=2)
    plate_wechselschild_with: PlateAssignmentRef | None = None


class ServiceOrderPartiesUpdate(CamelModel):
    """Change the contact, the invoice recipient, the driver or the responsible
    advisor (table 3.1; KAN-866). A field left out stays; `driverContactId: null`
    removes the driver, `advisorUserId: null` leaves the order without an advisor."""

    contact_id: uuid.UUID | None = None
    invoice_recipient_contact_id: uuid.UUID | None = None
    driver_contact_id: uuid.UUID | None = None
    # KAN-866: a user who acts in the Betrieb, active or invited (422 otherwise).
    advisor_user_id: uuid.UUID | None = None


class ServiceOrderCancel(CamelModel):
    reason: str = Field(max_length=500)


class JobCreate(CamelModel):
    name: str = Field(max_length=200)
    billing_category: BillingCategory = BillingCategory.CUSTOMER


class JobUpdate(CamelModel):
    name: str = Field(max_length=200)


class PositionCreate(CamelModel):
    """D13 «Position»: labour at a fixed price, labour by time, text, or an article.

    Labour names its category. By time, `time` is typed in the Betrieb's unit
    at the order's location (hours or work units); `timeUnit`, when sent, is
    the unit the screen showed, and a different unit in force is refused
    rather than read in the wrong one. A price left out is proposed from the
    Betrieb's labour rates (by time); a typed price leads, net or gross.

    KAN-964 PR-4: an article names `articleId` and its `quantity` in the
    article's unit; a price left out is the one Parts proposes now (decision
    105); an empty `text` is the article's name."""

    kind: PositionKind
    text: str = Field(default="", max_length=1000)
    # KAN-964 PR-4: the article position's article and quantity (a decimal string).
    article_id: uuid.UUID | None = None
    quantity: DecimalStr | None = None
    labour_category_id: uuid.UUID | None = None
    time: DecimalStr | None = None
    time_unit: LabourTimeUnit | None = None
    unit_price: DecimalStr | None = None
    price_entered: PriceEntry | None = None
    # KAN-815 (section 3.6): «Prüfung nötig» — labour only.
    check_needed: bool = False
    # KAN-811, check 6: confirmed while somebody is clocked on an accepted job.
    confirm_while_clocked: bool = False


class PositionUpdate(CamelModel):
    """Change a position. A field left out stays; `unitPrice: null` on labour
    by time takes the proposed rate again, on an article the price Parts
    proposes now. An article line's `quantity` is its own (KAN-964 PR-4)."""

    text: str | None = Field(default=None, max_length=1000)
    quantity: DecimalStr | None = None
    labour_category_id: uuid.UUID | None = None
    time: DecimalStr | None = None
    time_unit: LabourTimeUnit | None = None
    unit_price: DecimalStr | None = None
    price_entered: PriceEntry | None = None
    # KAN-815 (section 3.6): «Prüfung nötig» — labour only; left out, it stays.
    check_needed: bool | None = None
    # KAN-811, check 6: confirmed while somebody is clocked on an accepted job.
    confirm_while_clocked: bool = False


class JobAnswerEntry(CamelModel):
    """One job's answer in D8. `note` is required for «declined»; `hoursBilled` is
    asked only when an accepted job with clocked time is declined (ruling 48)."""

    job_id: uuid.UUID
    result: AnswerResult
    note: str | None = Field(default=None, max_length=1000)
    hours_billed: bool | None = None


class ServiceOrderAnswersCreate(CamelModel):
    """D8 «Antwort erfassen» (KAN-811): how the answer came, and one entry per job answered."""

    channel: AnswerChannel
    jobs: list[JobAnswerEntry] = Field(max_length=200)


class QualityCheckCreate(CamelModel):
    """D10 «Qualitätskontrolle» (KAN-815): passed or not; a fail needs its note. Somebody who
    clocked on the order gives `selfCheckReason` and the check is a «Selbstkontrolle» (ruling
    227, KAN-1103); optional, so no client breaks. A reason from somebody who did not clock on the
    order is not kept: his check is not a self-check (a stale dialog never makes one)."""

    passed: bool
    note: str | None = Field(default=None, max_length=1000)
    self_check_reason: str | None = Field(default=None, max_length=1000)


class ArrivalCreate(CamelModel):
    """D14 «Fahrzeug ist da» (KAN-813): the mileage (required, a whole number from 0),
    the key tag, the parking place and a remark."""

    mileage: int
    key_tag: str | None = Field(default=None, max_length=50)
    parking_place: str | None = Field(default=None, max_length=100)
    remark: str | None = Field(default=None, max_length=1000)
    # KAN-862 (criterion 3): the car's VIN, when it comes with the car — entered first, so the arrival
    # lands on the car's record. Only for an order whose VIN is missing, or the VIN its record already
    # has (a retry); a record the VIN names that is here already is refused (`service_order_vin_car_here`,
    # ADR-242 T20). `alsoOrderIds` and `shownOrderIds` as on «VIN eintragen».
    vin: str | None = Field(default=None, max_length=32)
    also_order_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    shown_order_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    # KAN-942: the desk's answer about the plate, as on «VIN eintragen».
    plate_move_from: list[PlateAssignmentRef] = Field(default_factory=list, max_length=2)
    plate_wechselschild_with: PlateAssignmentRef | None = None


class HandoverPaymentCreate(CamelModel):
    """KAN-1005 (ruling 210, check 52): what the customer with a Kreditsperre paid at the handover —
    the amount in CHF (a decimal string, up to two decimals) and how. Who took it and when are the
    signed-in user and the moment of the handover."""

    amount: DecimalStr
    method: PaymentMethod


class HandoverCreate(CamelModel):
    """D12 «Fahrzeug übergeben» (KAN-817, table 3.4): who takes the car — the order's contact, the
    driver, or another person by name (`takenByName`) —, that the key was handed over, the
    mileage, and with a Kreditsperre the payment (KAN-1005, check 52: amount and method; it
    replaces the tick «payment received», ruling 210). Without a Kreditsperre `payment` is left
    out (a payment sent then is 422 `service_stay_payment_not_asked`)."""

    taken_by: TakerKind
    taken_by_name: str | None = Field(default=None, max_length=200)
    key_handed_over: bool
    mileage: int
    payment: HandoverPaymentCreate | None = None


class PaymentCorrectionCreate(CamelModel):
    """KAN-1005 (ruling 210): a wrong payment entry is corrected by a new entry with a reason; the
    entry itself is never changed."""

    amount: DecimalStr
    method: PaymentMethod
    reason: str = Field(max_length=500)


class StayPaymentRead(CamelModel):
    """One payment entry of the handover (KAN-1005): the amount, how it was paid, who took it and
    when; a correction names the entry it corrects and why. `correctedById` names the entry that
    corrects this one (none: it is the latest, what counts as paid)."""

    id: uuid.UUID
    amount: Decimal
    method: PaymentMethod
    taken_by: uuid.UUID
    taken_by_label: str
    taken_at: dt.datetime
    corrects_payment_id: uuid.UUID | None = None
    correction_reason: str | None = None
    corrected_by_id: uuid.UUID | None = None


class CancelledDepartureCreate(CamelModel):
    """«Fahrzeug geht: festhalten» on a cancelled order (KAN-817, check 41): who took the car,
    and when."""

    taken_by_name: str = Field(max_length=200)
    departed_at: dt.datetime


# --- reads ------------------------------------------------------------------------------


class PartyRead(CamelModel):
    contact_id: uuid.UUID
    label: str


class UnitPriceRead(CamelModel):
    """The price as typed (`amount`, `entered`) and both figures as shown:
    the typed one as typed, the other to four decimals (decision 15)."""

    amount: Decimal
    entered: PriceEntry
    vat_rate: Decimal
    net: Decimal
    gross: Decimal


class LabourTimeRead(CamelModel):
    """The time as typed, in the unit it was typed in (check 47: «9 AW»), and in hours."""

    quantity: Decimal
    unit: LabourTimeUnit
    work_units_per_hour: Decimal | None
    hours: Decimal


class PositionArticleRead(CamelModel):
    """KAN-964 PR-4: the article of an article line — Parts' id, our number and its name as the
    line keeps them (refreshed nightly on an open order), the unit's name, «in the house»."""

    article_id: uuid.UUID
    number: str
    name: str
    unit: str
    in_house: bool


class PositionCostRead(CamelModel):
    """KAN-964 PR-4 (decisions 103, 104): an article line's cost, net — per unit and for the line,
    to the Rappen. `missing`: no purchase price was kept; the cost counts as 0 («cost missing»).
    Only with «see purchase prices and cost» (section 3.19; check 153): null otherwise."""

    unit_cost: Decimal
    line_cost: Decimal
    missing: bool


class PositionRead(CamelModel):
    id: uuid.UUID
    job_id: uuid.UUID
    sort_index: int
    kind: PositionKind
    state: PositionState
    text: str
    labour_category_id: uuid.UUID | None
    labour_category_label: str | None
    time: LabourTimeRead | None
    # «Prüfung nötig» (section 3.6): typed on D13 or copied from a catalogue package (KAN-818); read by the check (KAN-815).
    check_needed: bool
    # KAN-891: this position holds a failed check open (`workshop_status.fail_positions`): its
    # «Prüfung nötig» is not unticked, nor it or its job deleted, until a pass or the customer's
    # no or stop (409 `service_order_check_failed_open`). D13 shows the tick held.
    holds_failed_check: bool = False
    unit_price: UnitPriceRead | None
    # The line, net and gross, to the Rappen (ADR-212: both shown in one line).
    line_net: Decimal | None
    line_gross: Decimal | None
    # KAN-1005 PR-6 (D4 follow-up A, check 143): this line on an «Ergänzung» asks a change of an
    # accepted line as a whole — the line it would replace, and what the customer agreed to for it
    # (`additions.agreed_line`; the difference is «+CHF x more than accepted»). A yes moves this
    # line's figures onto it.
    replaces_position_id: uuid.UUID | None = None
    replaces_text: str | None = None
    replaces_line_gross: Decimal | None = None
    # This line's figure incl. VAT minus the agreed one, to the Rappen: «+CHF x mehr als angenommen».
    replaces_more_gross: Decimal | None = None
    # KAN-816: the chosen time to bill, in minutes; the line's figures and the order's total then
    # count it instead of the offered `time` (check 14). Null: not chosen.
    time_to_bill_minutes: Decimal | None = None
    rate_source: RateSource | None
    labour_rate_id: uuid.UUID | None
    rate_valid_from: dt.date | None
    priced_at: dt.datetime | None
    priced_by: uuid.UUID | None
    # Who entered the price (section 3.2, check 3): the user's name, or null when unknown.
    priced_by_label: str | None = None
    # «Done» (table 3.3): when and by whom (the technician's name). KAN-1005 (ruling 211, check 50):
    # «done for» him at the desk also says who recorded it (the name as it stood) and why.
    done_at: dt.datetime | None = None
    done_by: uuid.UUID | None = None
    done_by_label: str | None = None
    done_recorded_by_label: str | None = None
    done_reason: str | None = None
    # KAN-964 PR-4: an article line's article, its quantity in the article's unit, where its price
    # came from (ruling 18), and its cost (null without «see purchase prices and cost»).
    article: PositionArticleRead | None = None
    quantity: Decimal | None = None
    price_source: ArticlePriceSource | None = None
    cost: Annotated[PositionCostRead | None, WORKSHOP_FIGURE] = None


class AmountRead(CamelModel):
    """A job's amount, net and incl. VAT, to the Rappen."""

    net: Decimal
    gross: Decimal


class JobAnswerLineRead(CamelModel):
    """One line of the job as the customer answered it (ADR-278 (1), check 213; KAN-1005):
    copied when the answer was recorded, whatever the job's lines became since. `quantity`
    is the time as typed (with `timeUnit`), 1 at a fixed price, null for a text;
    `unitPrice` and the line's figures as they were shown then."""

    id: uuid.UUID
    position_id: uuid.UUID
    kind: PositionKind
    text: str
    quantity: Decimal | None
    time_unit: LabourTimeUnit | None
    work_units_per_hour: Decimal | None
    unit_price: UnitPriceRead | None
    line_net: Decimal | None
    line_gross: Decimal | None
    # KAN-1005 PR-6: on an «Ergänzung», the accepted line this one asked to change as a whole.
    replaces_position_id: uuid.UUID | None = None
    # KAN-964 PR-4 (ADR-278 (1)): an article line's article and unit as they stood.
    article_id: uuid.UUID | None = None
    article_number: str | None = None
    unit: str | None = None


class OrderArticleProposalRead(CamelModel):
    """The price a new line of the article would take now (decision 105), as Parts keeps it (net
    or with VAT, P7) and from where (ruling 18)."""

    amount: Decimal
    entered: PriceEntry
    source: ArticlePriceSource


class OrderArticleRead(CamelModel):
    """KAN-964 PR-4: an article as the line dialog finds it for this order (at the order's
    location). `proposal` null: no price — the advisor types; a proposal worked out from the
    purchase price is left out, with `purchasePrice`, for a reader without «see purchase prices
    and cost» (ruling 198)."""

    article_id: uuid.UUID
    number: str
    name: str
    unit: str
    unit_takes_decimals: bool
    article_group_name: str
    may_add_without_asking: bool
    in_house: bool
    kept_on_shelf: bool
    is_unchecked: bool
    proposal: OrderArticleProposalRead | None
    purchase_price: Annotated[Decimal | None, WORKSHOP_FIGURE]


class JobAnswerRead(CamelModel):
    """One recorded answer (KAN-811): who, how and when, and the amount said yes to
    (null when the job had no price yet, ruling 167). `lines`: the job's lines as they
    stood (KAN-1005); empty for an answer recorded before they were kept."""

    id: uuid.UUID
    result: AnswerResult
    channel: AnswerChannel
    note: str | None
    amount: AmountRead | None
    hours_billed: bool | None
    recorded_at: dt.datetime
    recorded_by: uuid.UUID | None
    recorded_by_label: str | None
    lines: list[JobAnswerLineRead] = Field(default_factory=list)


class RemovedJobRead(CamelModel):
    """A job that had an answer and was removed (ADR-278 (2); KAN-1005 D1 = A, Anto
    2026-12-06): read-only, with who removed it and when, and its answers with the lines as
    the customer answered them. Never changed again."""

    id: uuid.UUID
    name: str
    billing_category: BillingCategory
    removed_at: dt.datetime
    removed_by: uuid.UUID | None
    removed_by_label: str | None
    answers: list[JobAnswerRead]
    # KAN-1005 PR-6: a removed «Ergänzung n» says its n.
    addition_number: int | None = None


class JobRead(CamelModel):
    id: uuid.UUID
    sort_index: int
    name: str
    billing_category: BillingCategory
    answer_state: JobAnswerState
    answered_at: dt.datetime | None
    answered_by: uuid.UUID | None
    positions: list[PositionRead]
    # KAN-811. The job's amount now (null while nothing on it has a price).
    amount: AmountRead | None = None
    # «Accepted before: CHF x» (ruling 30): set while the job waits again after its amount changed.
    accepted_before: AmountRead | None = None
    # Every answer of the job, oldest first.
    answers: list[JobAnswerRead] = Field(default_factory=list)
    # «Stopped» (ruling 48): the customer stopped the job after work started; `hoursBilled` is the choice.
    stopped: bool = False
    hours_billed: bool | None = None
    # Time was clocked on the job: declining it asks «hours billed or not» (check 8).
    time_clocked: bool = False
    # «Arbeit ohne Antwort» (ruling 49): waits for the answer while somebody is clocked on it.
    work_without_answer: bool = False
    # KAN-1005 PR-6 (D3 = A, check 136): «Ergänzung n» — the accepted job an asked addition belongs
    # to, and n (per order). The screens show «Ergänzung n: <name>».
    addition_of_job_id: uuid.UUID | None = None
    addition_number: int | None = None
    # What the «Ergänzung» costs more than what was accepted: its lines less the accepted lines its
    # copies would replace (D4 follow-up A, «+CHF x mehr als angenommen»). Null for another job.
    addition_more: AmountRead | None = None
    # KAN-1389 (slice 6, 3.1): what the job needs, where that came from, and the kind of work picked.
    needs: JobNeedsRead


class VatLineRead(CamelModel):
    rate: Decimal
    net: Decimal
    vat: Decimal


class PayerTotalRead(CamelModel):
    """One payer's total: the net sum, one VAT line per rate, the total, the
    cash rounding as its own line («Rundung») and the amount due."""

    payer: BillingCategory
    net: Decimal
    vat_lines: list[VatLineRead]
    vat: Decimal
    total: Decimal
    rounding: Decimal
    rounded_total: Decimal


class OrderTotalsRead(CamelModel):
    """Exit criterion 4: accepted, and still open (draft or waiting for the answer)."""

    accepted: list[PayerTotalRead]
    open: list[PayerTotalRead]


class CancellationRead(CamelModel):
    """Check 10: who cancelled, when and why."""

    cancelled_at: dt.datetime
    cancelled_by: uuid.UUID | None
    cancelled_by_label: str | None
    reason: str


class ServiceOrderSummary(CamelModel):
    """A row of the order list (D1)."""

    id: uuid.UUID
    version: int
    order_number: str
    state: ServiceOrderState
    order_date: dt.date
    location_id: uuid.UUID
    location_label: str
    contact: PartyRead
    # KAN-862 (ADR-242): null while the car has no VIN; the order then names its configuration.
    vehicle_id: uuid.UUID | None = None
    vehicle_configuration_id: uuid.UUID | None = None
    # «VIN fehlt»: the order names no vehicle record yet (D1's column and filter).
    vin_missing: bool = False
    vehicle_label: str
    # KAN-942: the car is named by its plate; its VIN beside it, null while the car has none.
    vehicle_vin: str | None = None
    # KAN-866: the responsible advisor (platform's user, rule 2's copy of the name); null = nobody.
    advisor_user_id: uuid.UUID | None = None
    advisor_label: str | None = None
    waiting_for_answer: bool
    # KAN-1136: a group can take an answer (a live job not stopped; check 150: one without a
    # position can). False → the row menu disables «Antwort erfassen» with its reason.
    has_answerable_job: bool
    created_at: dt.datetime
    # KAN-813, criterion 5: worked out, read from its projection; no endpoint sets it.
    # Null: a cancelled order whose car never came has no workshop status (KAN-950).
    workshop_status: WorkshopStatus | None = None
    # KAN-812 (decision 12): the appointment, the order's own times.
    drop_off_at: dt.datetime | None = None
    pick_up_at: dt.datetime | None = None
    # KAN-812 (check 21): why «Nicht erschienen» cannot be marked now, or null — the row menu's reason
    # (an enum since KAN-865, so the SPA's bundle keys are typed against it).
    no_show_refusal: NoShowMenuRefusal | None = None
    # KAN-815, KAN-891 (section 3.9): «Kontrolle nicht bestanden» — a fail still open (the latest check failed and
    # work it judged still needs it), read from the workshop-status projection.
    quality_check_failed: bool = False
    # KAN-817 (check 41): «Storniert: Fahrzeug steht noch bei uns» — a cancelled order whose car is
    # still in the house, until «Fahrzeug geht: festhalten» records who took it.
    car_still_here: bool = False
    # KAN-858 (ADR-060): the order's other facts, so each registry column has its value on the row.
    invoice_recipient: PartyRead
    driver: PartyRead | None = None
    cost_ceiling: Decimal | None = None
    ready_for_billing_at: dt.datetime | None = None
    cancelled_at: dt.datetime | None = None
    cancel_reason: str | None = None
    updated_at: dt.datetime


class QualityCheckRefusal(str, enum.Enum):
    """Why D10 offers no check now (KAN-815): the order is frozen, the work is not done,
    no position needs the check, or a pass still holds (KAN-880). Whether the reader clocked on the order (check 33) is
    `qualityCheckSelf` (ruling 227), not a refusal: he checks with a reason."""

    SERVICE_ORDER_FROZEN = "service_order_frozen"
    WORK_NOT_DONE = "service_order_check_work_not_done"
    NOT_NEEDED = "service_order_check_not_needed"
    PASSED_HOLDS = "service_order_check_passed_holds"


class QualityCheckRead(CamelModel):
    """One quality check (KAN-815, check 34): who, when, passed or not, the note; a
    «Selbstkontrolle» with its reason (ruling 227, KAN-1103)."""

    id: uuid.UUID
    passed: bool
    note: str | None
    checked_by: uuid.UUID
    checked_by_label: str
    checked_at: dt.datetime
    self_check: bool = False
    self_check_reason: str | None = None


class StayOrderRead(CamelModel):
    id: uuid.UUID
    order_number: str
    # KAN-817: the handover waits for every live order of the stay to be ready for billing (check 39).
    state: ServiceOrderState | None = None


class StayRead(CamelModel):
    """The stay of the car the order belongs to (KAN-813): the reception tab's arrival —
    who, when, how — and what was taken in."""

    id: uuid.UUID
    arrived_at: dt.datetime
    arrived_by: uuid.UUID | None
    arrived_by_label: str | None
    arrival_channel: ArrivalChannel
    arrival_mileage: int
    # The car's last reading at the arrival; a lower mileage is taken and flagged (check 22).
    previous_mileage: int | None
    mileage_below_previous: bool
    key_tag: str | None
    parking_place: str | None
    remark: str | None
    departed_at: dt.datetime | None
    # Every order the stay holds (check 23: a second order joins it).
    orders: list[StayOrderRead]
    # KAN-817 (D12): how the car left, who recorded it, who took it, the key, the mileage (a lower
    # one kept with its flag) and the payment tick, as stored (criterion 7).
    departure_kind: DepartureKind | None = None
    departed_by: uuid.UUID | None = None
    departed_by_label: str | None = None
    taken_by_kind: TakerKind | None = None
    taken_by_name: str | None = None
    key_handed_over: bool | None = None
    departure_mileage: int | None = None
    departure_previous_mileage: int | None = None
    departure_mileage_below_previous: bool = False
    # KAN-1232: what the handover compares a departure mileage against while the car is here — the
    # car's mileage now, never below this stay's arrival reading (`departure.last_known_mileage`),
    # so the dialog and the stored «lower» flag read one value. None once the car has left.
    handover_previous_mileage: int | None = None
    payment_received: bool | None = None
    # KAN-1005 (ruling 210): every payment entry of the handover, oldest first, corrections included.
    payments: list[StayPaymentRead] = Field(default_factory=list)
    # KAN-1005: handed over before the payment was a record — «recorded as a tick, amount not known».
    payment_amount_unknown: bool = False
    # KAN-817 (ruling 63, check 38): a running stay whose handover needs the payment recorded (KAN-1005).
    handover_needs_payment: bool = False
    # KAN-1073 (follow-up of KAN-1005 D2 = A): with `handoverNeedsPayment`, the total the payment
    # must cover: every live order that leaves with the car, counted as the handover's refusal
    # counts it (`departure.leaving_total`). Null otherwise.
    handover_total: Decimal | None = None
    # KAN-817 (criterion 3): the order's contact or driver is a company — never offered as who takes the car.
    contact_is_business: bool = False
    driver_is_business: bool = False


class VinEntry(CamelModel):
    """KAN-862 (criterion 3): «VIN eintragen» — the car's VIN, normalised and checked by Vehicle
    (17 letters and digits, never I, O or Q; a chassis number for a car first registered before 1981).
    `alsoOrderIds`: the other orders of this car before its VIN that the desk confirmed are the same car
    (Anto, 2026-12-03); the others are told apart and keep «VIN fehlt». Absent: all of them follow.
    `shownOrderIds`: the list the screen showed (`GET …/vin/other-orders`); any other list of the car's
    orders now is 409 `service_order_vin_orders_changed`, so no order is told apart unseen (ADR-242 T22).

    KAN-942: with the VIN the car's plate enters the group's register. Current on another car, it is
    409 `plate_current_on_other_vehicle` naming the car(s) in `details.holders`, and nothing is written;
    the desk's answer comes back on the same POST: `plateMoveFrom` (exactly the listed assignments: a
    new car, the other loses the plate) or `plateWechselschildWith` (the one other car's: both keep it).
    «That is the car» is the listed car's own `vin`."""

    vin: str = Field(max_length=32)
    also_order_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    shown_order_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    plate_move_from: list[PlateAssignmentRef] = Field(default_factory=list, max_length=2)
    plate_wechselschild_with: PlateAssignmentRef | None = None


class VinCorrectionOrderRead(CamelModel):
    """KAN-935: another order «VIN korrigieren» reaches. `alwaysFollows`: it names the car the VIN was
    entered on. The others name the car that VIN really belongs to, and are held by the running stay or
    by a past visit of this car; `proposed` ones were opened for this car since. `plate`: the one the
    order's car was typed with, null for a car chosen among the vehicles; with another plate than
    `VinCorrectionRead.plate` it is proposed only when it moved with this car before. The ticked ids are
    what `alsoOrderIds` sends; an unticked order is the other car's and is told apart from this one.
    Orders with the same `vehicleConfigurationId` name one car: ticked together or not at all (409
    `service_order_vin_correction_orders_together`)."""

    id: uuid.UUID
    order_number: str
    state: ServiceOrderState
    contact_label: str
    order_date: dt.date
    vehicle_configuration_id: uuid.UUID | None = None
    plate: str | None = None
    always_follows: bool
    proposed: bool


class VinCorrectionRead(CamelModel):
    """KAN-935: what the dialog «VIN korrigieren» opens with. `vin` and `plate` (the one the order's own
    car was typed with) are null and `orders` empty where no VIN was entered on the order (its car has none
    yet, or was chosen among the vehicles)."""

    vin: str | None = None
    plate: str | None = None
    orders: list[VinCorrectionOrderRead]


class VinCorrectionCreate(CamelModel):
    """KAN-935 (ruling 234) «VIN korrigieren»: the car's right VIN (or a pre-1981 car's chassis number),
    normalised and checked by Vehicle, and the reason, audited on every order that follows.
    `alsoOrderIds` and `shownOrderIds` as in `VinEntry`, against `GET …/vin-correction`; `alsoOrderIds`
    absent: the proposed ones follow."""

    new_vin: str = Field(max_length=32)
    reason: str = Field(min_length=1, max_length=500)
    also_order_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    shown_order_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reason must not be blank")
        return stripped


class CarBeforeVinOptionsRead(CamelModel):
    """KAN-862 (Anto, 2026-12-03): whether D2 may offer a typed car before its VIN — only where the
    Betrieb has no vehicle-data (auto-i-dat) connection; with one, the car is identified."""

    typed_car_allowed: bool


class CarInHouseRead(CamelModel):
    """KAN-862 (ADR-242): a car without its VIN in the house (a running stay) whose plate is the one
    asked — D2 offers it so a second order joins its stay; `vehicleConfigurationId` is what
    `POST /service-orders` then takes."""

    vehicle_configuration_id: uuid.UUID
    vehicle_label: str
    plate: str
    stay_id: uuid.UUID
    arrived_at: dt.datetime
    orders: list[StayOrderRead]


class KnownCarRead(CamelModel):
    """KAN-942: a car of the dealer group that carries the typed plate today, and the assignment
    (`plateId`, `version`) an answer in `POST /service-orders` names."""

    plate_id: uuid.UUID
    version: int
    plate: str
    valid_from: dt.date
    vehicle_id: uuid.UUID
    vehicle_number: str
    vin: str
    make: str | None
    model: str | None


class VinOtherOrderRead(CamelModel):
    """KAN-862 PR-3b: another order of the same car before its VIN, as «VIN eintragen» and «Fahrzeug ist
    da» list it, ticked (Anto, 2026-12-03: the desk sees and confirms). The ticked ids are what
    `alsoOrderIds` sends; an unticked order is another car."""

    id: uuid.UUID
    order_number: str
    state: ServiceOrderState
    contact_label: str
    order_date: dt.date
    # Held by the same running stay as the order the VIN is entered on: unticked, it leaves that stay.
    same_stay: bool


# --- the order in the planner (KAN-812) ------------------------------------------------------


class PlannerWarningConfirmation(CamelModel):
    """A warning of the planner shown to the advisor and booked against, sent back
    exactly as the refusal listed it (per warning, never per code; ADR-221 (2))."""

    code: WarningCode
    resource_id: uuid.UUID | None = None
    against_booking_id: uuid.UUID | None = None


class AppointmentSet(CamelModel):
    """Sets or moves the drop-off or the pick-up time; its slot in the planner
    moves with it (decision 12). `at` is the slot's start, on the planner's grid."""

    at: dt.datetime
    # The resources the slot holds (planning: at least one, at one location).
    resource_ids: list[uuid.UUID] = Field(min_length=1)
    confirmed_warnings: list[PlannerWarningConfirmation] = Field(default_factory=list)


class WorkBookingCreate(CamelModel):
    """PL3 «Einplanen»: work on a job, on one workplace, with the people picked.
    The car is the order's (decision 17)."""

    workplace_id: uuid.UUID
    person_ids: list[uuid.UUID] = Field(default_factory=list)
    starts_at: dt.datetime
    ends_at: dt.datetime
    confirmed_warnings: list[PlannerWarningConfirmation] = Field(default_factory=list)


class OrderBookingResourceRead(CamelModel):
    resource_id: uuid.UUID
    # `person` or `workplace` (planning's resource kind).
    kind: str
    label: str


class OrderBookingRead(CamelModel):
    """A booking of the order as Aftersales' projection holds it (criterion 6)."""

    booking_id: uuid.UUID
    job_id: uuid.UUID | None
    kind: OrderBookingKind
    status: OrderBookingStatus
    starts_at: dt.datetime
    ends_at: dt.datetime
    resources: list[OrderBookingResourceRead]
    person_count: int
    # «Neu einplanen»: planning's cause (`blocked`, `outside_drop_off_pick_up`,
    # `resource_deactivated`, `resource_moved`, `person_absent`) and since when; None when it is in place.
    replan_cause: str | None
    replan_since: dt.datetime | None
    started: bool


class JobPlanningRead(CamelModel):
    """Criterion 1: a job's bookings, hours sold, hours planned and the number of people."""

    job_id: uuid.UUID
    # The labour time of the job's positions, in hours (null: no labour time on it).
    hours_sold: Decimal | None
    # Each booked work's length times its people (person-hours).
    hours_planned: Decimal
    # The different people booked on the job.
    people: int
    bookable: bool
    bookings: list[OrderBookingRead]
    # KAN-1389 (slice 6, 3.1): «Anforderungen unbekannt» while `unknown` (ruling 31), and the hours
    # to plan — typed, else sold, else one step of the grid, said by `source` (check 605).
    needs_state: JobNeedsState
    hours_to_plan: HoursToPlanRead


class AppointmentSlotRead(CamelModel):
    """The drop-off or the pick-up: the order's time and the slot carrying it."""

    at: dt.datetime | None
    booking_id: uuid.UUID | None
    # The slot holds its time in the planner (false: none reserved, or released there).
    reserved: bool
    resources: list[OrderBookingResourceRead]


class NoShowRead(CamelModel):
    """«Nicht erschienen» (decision 323): kept with who and when, and what ended it."""

    id: uuid.UUID
    missed_drop_off_at: dt.datetime
    marked_at: dt.datetime
    marked_by: uuid.UUID | None
    marked_by_label: str | None
    ended_at: dt.datetime | None
    ended_reason: NoShowEnd | None


class OrderPlanningRead(CamelModel):
    """PL3, the planning tab, and the marks of section 3.9 — worked out on read."""

    drop_off: AppointmentSlotRead
    pick_up: AppointmentSlotRead
    # The progress line's «Eingeplant» (KAN-1266, KAN-950): `order_bookings.was_planned`.
    planned: bool
    # «Fertig laut Plan»: the latest end of the order's booked work.
    planned_finish_at: dt.datetime | None
    # «Verspätet»: the drop-off time passed, the car is not here, no no-show marked.
    late: bool
    # «Abholung gefährdet»: the pick-up is ahead and the plan does not hold it.
    pick_up_at_risk: bool
    # «Abholung überfällig»: the pick-up time passed and the car is still here.
    pick_up_overdue: bool
    # «Neu einplanen»: the order's booked work marked by the planner.
    replan_count: int
    no_show: NoShowRead | None
    no_show_history: list[NoShowRead]
    # Check 21: «Nicht erschienen» is offered only once the drop-off time has passed.
    no_show_possible: bool
    no_show_refusal: NoShowMenuRefusal | None
    jobs: list[JobPlanningRead]
    # Work of a job deleted since: what started is kept in the planner (check 20) and shown here.
    detached_bookings: list[OrderBookingRead] = Field(default_factory=list)


class ServiceOrderRead(ServiceOrderSummary):
    invoice_recipient: PartyRead
    driver: PartyRead | None
    jobs: list[JobRead]
    # KAN-1005 (D1 = A): «Entfernte Gruppen», removed jobs with their answers, oldest removal first.
    removed_jobs: list[RemovedJobRead] = Field(default_factory=list)
    totals: OrderTotalsRead
    cancellation: CancellationRead | None
    # «Arbeit ohne Antwort» on the order (section 3.9): a job of it has work without an answer.
    work_without_answer: bool = False
    # KAN-813: the car's stay (running, else the last), and the car's mileage now: vehicle's latest
    # reading, or this order's own stay's while that is the newer one (KAN-1653, `car_mileage.py`).
    stay: StayRead | None = None
    vehicle_mileage: int | None = None
    # KAN-1334: the top of the order — the car's plate (a known car's current one in the caller's
    # group's register, ADR-361; a car before its VIN its configuration's) and the customer's
    # usable phone to call (contact's projections, mobile first); null without one. Read on every
    # order read, never stored here.
    vehicle_plate: str | None = None
    contact_phone: str | None = None
    # KAN-950: the car's Stammnummer, shown beside its VIN — the vehicle record's, read likewise;
    # null when the record has none and for a car before its VIN (no record yet).
    vehicle_stammnummer: str | None = None
    # KAN-812: the order in the planner (PL3), worked out on read.
    planning: OrderPlanningRead
    # KAN-815 (D10, check 34): every quality check, newest first; a later pass never hides an earlier fail.
    quality_checks: list[QualityCheckRead] = Field(default_factory=list)
    # KAN-815 (D10): whether a check can be recorded now, or why not (null: it can).
    quality_check_refusal: QualityCheckRefusal | None = None
    # Ruling 227 (KAN-1103): the reader clocked on this order — his check is a «Selbstkontrolle»
    # and D10 asks him for the reason. False when the read names no reader.
    quality_check_self: bool = False
    updated_at: dt.datetime


class ServiceOrderPage(CamelModel):
    items: list[ServiceOrderSummary]
    next_cursor: str | None
    total: int
    total_is_estimate: bool


class LabourRateProposalRead(CamelModel):
    """«Which rate applies here» for a labour category on this order (check 11):
    the invoice recipient's agreement first, else the category rate at the
    order's location on the order's day. `found: false` when there is none."""

    labour_category_id: uuid.UUID
    found: bool
    source: RateSource | None
    labour_rate_id: uuid.UUID | None
    valid_from: dt.date | None
    unit_price: UnitPriceRead | None
    time_unit: LabourTimeUnit
    work_units_per_hour: Decimal | None


class HistoryEntryRead(CamelModel):
    """One entry of the order's history: the platform audit trail."""

    id: uuid.UUID
    action: str
    actor_id: uuid.UUID | None
    actor_label: str | None
    before: dict | None
    after: dict | None
    reason: str | None
    created_at: dt.datetime


class HistoryRead(CamelModel):
    items: list[HistoryEntryRead]
