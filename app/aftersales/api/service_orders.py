"""The workshop order's endpoints (KAN-810; D1 order list, D2 new order, D3 the
order with its positions, overview and history, D13 position, D16 cancel; D8
the customer's answer, KAN-811; D10 the quality check, KAN-815).

Every route sits behind the `aftersales` module switch, router-level, so a
Betrieb without the module gets 404 for everybody before any role check
(D-A-04, check 42), and behind the matrix row `service_orders`: aftersales,
parts, finance and the auditor read, aftersales writes, the manager does
everything (ruling 180). The tenant is the token's (rule 7). The order is the
aggregate: every change takes `If-Match` with the order's version and
answers the order as it is now. A route decides no rule: it calls the
services.
"""

import dataclasses
import uuid
from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.schemas.service_order import (
    AppointmentSet,
    ArrivalCreate,
    CancelledDepartureCreate,
    CarBeforeVinOptionsRead,
    CarInHouseRead,
    HandoverCreate,
    HistoryRead,
    JobCreate,
    JobUpdate,
    KnownCarRead,
    LabourRateProposalRead,
    OrderArticleRead,
    PaymentCorrectionCreate,
    PositionCreate,
    PositionUpdate,
    QualityCheckCreate,
    ServiceOrderAnswersCreate,
    ServiceOrderCancel,
    ServiceOrderCreate,
    ServiceOrderPage,
    ServiceOrderPartiesUpdate,
    ServiceOrderRead,
    StayOrderRead,
    VinCorrectionCreate,
    VinCorrectionOrderRead,
    VinCorrectionRead,
    VinEntry,
    VinOtherOrderRead,
    WorkBookingCreate,
)
from app.aftersales.schemas.service_package import JobPackageCopy, PackageJobCreate
from app.aftersales.schemas.workshop import PositionDoneFor
from app.aftersales.services import (
    answers,
    appointment,
    clocks,
    departure,
    order_read,
    order_work,
    positions,
    quality_checks,
    service_packages,
    stays,
    vin_arrival,
    vin_correction,
    vin_correction_car,
    work_ends,
    workshop_status,
)
from app.aftersales.services import service_order as service
from app.aftersales.services.car_before_vin import cars_in_house_by_plate
from app.aftersales.services.contact_orders import ContactOrders, orders_of
from app.aftersales.services.order_grid import (
    DEFAULT_SERVICE_ORDER_SORT,
    SERVICE_ORDER_COLUMNS,
    service_order_grid_schema,
)
from app.core.auth import Principal
from app.core.concurrency import check_version, require_if_match
from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, UnprocessableEntityError
from app.core.idempotent_route import IdempotentRoute
from app.core.list_query import GridSchemaRead, parse_list_query
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    may_read,
    read_settings_of,
    require_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.db import get_db, get_session_factory
from app.parts.public import search_articles
from app.planning.public import ConfirmedWarning
from app.platform.public import get_active_user_acting_in
from app.vehicle.public import PlateAnswer, PlateVersionRef, has_vehicle_data_connection, known_cars_by_plate

router = APIRouter(
    tags=["aftersales"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)
settings = get_settings()

# Check 6 (ruling 49): a change of an accepted job while somebody is clocked on it is
# refused with `service_order_job_clocked_confirm`, naming the people, until it is sent
# again confirmed — the SPA's «ask first». POST and PATCH carry `confirmWhileClocked`
# in the body (an idempotent POST stores its body, never a query); DELETE, which has no
# body, as this query parameter.
_CONFIRM = Query(default=False, alias="confirmWhileClocked")

_READ = "service_orders"


def _locked(db: Session, principal: Principal, order_id: uuid.UUID, if_match: int) -> ServiceOrder:
    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id, lock=True)
    check_version(order.version, if_match, entity_name="Service order")
    return order


def _sees_cost(db: Session, principal: Principal) -> bool:
    """«See purchase prices and cost» (section 3.19, ruling 198; check 153): an article line's cost —
    the Betrieb's read setting included (KAN-872), as Parts' own purchase-price check reads it."""

    return may_read(
        "parts_purchase_prices",
        roles=principal.roles,
        is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )


def _plate_answer(body: ServiceOrderCreate | VinEntry | ArrivalCreate) -> PlateAnswer:
    """KAN-942: what the desk answered about the car(s) the plate is on, in Vehicle's terms."""

    joined = body.plate_wechselschild_with
    return PlateAnswer(
        move_from=[PlateVersionRef(ref.plate_id, ref.version) for ref in body.plate_move_from],
        wechselschild_with=PlateVersionRef(joined.plate_id, joined.version) if joined is not None else None,
    )


def _read(db: Session, principal: Principal, order_id: uuid.UUID) -> ServiceOrderRead:
    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    return order_read.order_read(
        db, order=order, group_id=principal.group_id, reader_id=principal.user_id, sees_cost=_sees_cost(db, principal)
    )


def _read_after(
    db: Session, principal: Principal, order: ServiceOrder, refreshed: workshop_status.Refreshed
) -> ServiceOrderRead:
    """The order a write answers (KAN-1039): the order it locked and what its last refresh read
    and worked out — the write added or deleted none of those rows after it."""

    return order_read.order_read(
        db, order=order, group_id=principal.group_id, refreshed=refreshed, reader_id=principal.user_id,
        sees_cost=_sees_cost(db, principal),
    )


@router.get(
    "/service-orders/grid-schema",
    response_model=GridSchemaRead,
    description=(
        "KAN-848: the order list's column registry — every field, its type, the conditions `filter` takes on it, "
        "whether it sorts, its label key, whether the grid shows it by default and (an enum) its options. The SPA "
        "takes the sortable headers from it."
    ),
)
def get_service_order_grid_schema(principal: Principal = Depends(require_read(_READ))):
    return service_order_grid_schema()


@router.get("/service-orders", response_model=ServiceOrderPage)
def list_service_orders(
    chip: str | None = Query(
        default=None, description="in_workshop|waiting_for_answer|ready_for_billing|arriving_today|pick_up_today|unassigned"
    ),
    filter: list[str] | None = Query(
        default=None,
        description=(
            "KAN-848: one predicate per parameter, `field:operator[:value]`, repeatable (ANDed). Fields, operators "
            "and enum values come from `GET /v1/service-orders/grid-schema`; anything else is 422 "
            "(`details.reason`: unknown_field, operator_not_allowed, filter_malformed, invalid_filter_value)."
        ),
    ),
    state: ServiceOrderState | None = Query(
        default=None, description="The order's state — the same as `filter=state:is:<code>`."
    ),
    q: str | None = None,
    contact_id: uuid.UUID | None = Query(
        default=None, alias="contactId", description="KAN-1668: the orders naming this contact in any of its three roles."
    ),
    contact_orders: ContactOrders | None = Query(
        default=None, alias="contactOrders", description="KAN-1668: only that contact's open or done orders."
    ),
    sort: str | None = Query(
        default=None, description="Any grid-schema field that sorts, e.g. 'contactLabel:asc,orderDate:desc'"
    ),
    limit: int = Query(default=settings.pagination_default_limit, ge=1, le=settings.pagination_max_limit),
    cursor: str | None = Query(default=None),
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    if chip is not None and chip not in service.CHIPS:
        raise BadRequestError(f"Unknown chip '{chip}'.", details={"chips": list(service.CHIPS)})
    if contact_orders is not None and contact_id is None:
        raise BadRequestError("`contactOrders` narrows the orders of a contact: name it in `contactId`.")
    query = parse_list_query(
        SERVICE_ORDER_COLUMNS,
        filters=[*([f"state:is:{state.value}"] if state is not None else []), *(filter or [])],
        sort=sort,
        default_sort=DEFAULT_SERVICE_ORDER_SORT,
        limit=limit,
        cursor=cursor,
    )
    rows, next_cursor, total, total_is_estimate = service.list_orders(
        db, tenant_id=principal.tenant_id, chip=chip, q=q, query=query,
        narrowed_to=orders_of(contact_id, contact_orders) if contact_id is not None else (),
    )
    return ServiceOrderPage(
        items=order_read.summaries(db, rows), next_cursor=next_cursor, total=total, total_is_estimate=total_is_estimate
    )


@router.post("/service-orders", response_model=ServiceOrderRead, status_code=201)
def create_service_order(
    body: ServiceOrderCreate,
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    order = service.create_order(
        db,
        tenant_id=principal.tenant_id,
        group_id=principal.group_id,
        actor_id=principal.user_id,
        location_id=body.location_id,
        contact_id=body.contact_id,
        invoice_recipient_contact_id=body.invoice_recipient_contact_id,
        driver_contact_id=body.driver_contact_id,
        vehicle_id=body.vehicle_id,
        vehicle_configuration_id=body.vehicle_configuration_id,
        plate_answer=_plate_answer(body),
    )
    return order_read.order_read(
        db, order=order, group_id=principal.group_id, reader_id=principal.user_id, sees_cost=_sees_cost(db, principal)
    )


@router.get(
    "/service-orders/car-before-vin",
    response_model=CarBeforeVinOptionsRead,
    description=(
        "KAN-862: whether «Fahrzeug ohne VIN» may offer a typed car — only where the Betrieb has no vehicle-data "
        "(auto-i-dat) connection; with one, the car is identified through «find the car»."
    ),
)
def get_car_before_vin_options(
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    return CarBeforeVinOptionsRead(typed_car_allowed=not has_vehicle_data_connection(db, tenant_id=principal.tenant_id))


@router.get(
    "/service-orders/car-in-house",
    response_model=list[CarInHouseRead],
    description=(
        "KAN-862: the cars without their VIN in the house at the Betrieb whose plate is exactly `plate` (spaces "
        "and case ignored). The plate is the car's configuration's, the workshop's own data — no plate-register read."
    ),
)
def get_car_in_house(
    plate: str = Query(min_length=1, max_length=32),
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    return [
        CarInHouseRead(
            vehicle_configuration_id=car.configuration_id,
            vehicle_label=car.vehicle_label,
            plate=car.plate,
            stay_id=car.stay_id,
            arrived_at=car.arrived_at,
            orders=[
                StayOrderRead(id=order_id, order_number=number, state=state) for order_id, number, state in car.orders
            ],
        )
        for car in cars_in_house_by_plate(db, tenant_id=principal.tenant_id, plate=plate)
    ]


@router.get(
    "/service-orders/known-cars",
    response_model=list[KnownCarRead],
    description=(
        "KAN-942: the one or two cars of the dealer group that carry exactly `plate` today (spaces, dots and case "
        "ignored; a text that is no Swiss plate names none), for «Neuer Auftrag» to ask which car it is before the "
        "order is saved. With `vehicleConfigurationId`, a car before its VIN, none once its Wechselschild was "
        "answered. Never a list of plates: a part of one finds nothing."
    ),
)
def get_known_cars(
    plate: str = Query(min_length=1, max_length=32),
    vehicle_configuration_id: uuid.UUID | None = Query(default=None, alias="vehicleConfigurationId"),
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    return [
        KnownCarRead(**dataclasses.asdict(car))
        for car in known_cars_by_plate(
            db,
            tenant_id=principal.tenant_id,
            group_id=principal.group_id,
            typed=plate,
            configuration_id=vehicle_configuration_id,
        )
    ]


@router.get("/service-orders/{order_id}", response_model=ServiceOrderRead)
def get_service_order(
    order_id: uuid.UUID,
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    return _read(db, principal, order_id)


@router.patch("/service-orders/{order_id}", response_model=ServiceOrderRead)
def change_service_order_parties(
    order_id: uuid.UUID,
    body: ServiceOrderPartiesUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    # KAN-837: the new contacts' merge locks before the order's row lock, the order
    # aftersales.contact_merged takes them in.
    service.lock_order_contacts(db, [value for name, value in changes.items() if name != "advisor_user_id"])
    order = _locked(db, principal, order_id, if_match)
    service.change_parties(db, order=order, group_id=principal.group_id, actor_id=principal.user_id, changes=changes)
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/cancel", response_model=ServiceOrderRead)
def cancel_service_order(
    order_id: uuid.UUID,
    body: ServiceOrderCancel,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    order = _locked(db, principal, order_id, if_match)
    service.cancel_order(
        db, order=order, actor_id=principal.user_id, reason=body.reason, session_factory=session_factory
    )
    return _read(db, principal, order_id)


@router.get("/service-orders/{order_id}/history", response_model=HistoryRead)
def get_service_order_history(
    order_id: uuid.UUID,
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    return order_read.history(db, order=order, group_id=principal.group_id, sees_cost=_sees_cost(db, principal))


@router.get("/service-orders/{order_id}/labour-rate-proposal", response_model=LabourRateProposalRead)
def get_labour_rate_proposal(
    order_id: uuid.UUID,
    labour_category_id: uuid.UUID = Query(alias="labourCategoryId"),
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    """D13: the rate a labour position of this category would take (check 11), and
    the unit its time is typed in here (ruling 183)."""

    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    proposal = positions.propose_rate(db, order=order, category_id=labour_category_id)
    return order_read.proposal_read(proposal, positions.time_unit_in_force(db, order=order))


@router.get("/service-orders/{order_id}/articles", response_model=list[OrderArticleRead])
def search_order_articles(
    order_id: uuid.UUID,
    q: str = Query(default="", max_length=200),
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-964 PR-4 (D13 «Artikel», decision 141): the Betrieb's active articles every word of `q`
    finds, by number, at most 25, each with the price a new line would take now at the order's
    location (decision 105, its source and basis) — no word, no article."""

    order = service.get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    sees_cost = _sees_cost(db, principal)
    found = search_articles(db, dealership_id=order.tenant_id, location_id=order.location_id, q=q)
    return [order_read.article_read(article, sees_cost=sees_cost) for article in found]


# --- the customer's answer (KAN-811) -----------------------------------------------------------


@router.post("/service-orders/{order_id}/answers", response_model=ServiceOrderRead, status_code=201)
def record_answers(
    order_id: uuid.UUID,
    body: ServiceOrderAnswersCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """D8 «Antwort erfassen»: the customer's answer to one or more jobs, and how it came."""

    order = _locked(db, principal, order_id, if_match)
    refreshed = answers.record_answers(
        db,
        order=order,
        actor_id=principal.user_id,
        channel=body.channel,
        answers=[
            answers.JobAnswerInput(job_id=e.job_id, result=e.result, note=e.note, hours_billed=e.hours_billed)
            for e in body.jobs
        ],
        session_factory=session_factory,
    )
    return _read_after(db, principal, order, refreshed)


# --- the stay of the car (KAN-813) ---------------------------------------------------------------


@router.post("/service-orders/{order_id}/arrival", response_model=ServiceOrderRead, status_code=201)
def receive_car(
    order_id: uuid.UUID,
    body: ArrivalCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """D14 «Fahrzeug ist da»: the car of the order is here (check 22-24)."""

    data = stays.ArrivalInput(mileage=body.mileage, key_tag=body.key_tag, parking_place=body.parking_place,
                              remark=body.remark)
    expected: int | None = if_match
    if body.vin:
        # KAN-862: the VIN that came with the car is entered first; the arrival then lands on the record.
        # What the desk typed is judged before the VIN is written; None: the order joined its car's stay.
        stays.refuse_invalid_arrival(data)
        expected = vin_arrival.enter_vin_on_arrival(
            db, tenant_id=principal.tenant_id, group_id=principal.group_id, order_id=order_id,
            expected_version=if_match, vin=body.vin, actor_id=principal.user_id,
            also_order_ids=body.also_order_ids, shown_order_ids=body.shown_order_ids,
            plate_answer=_plate_answer(body),
        )
    if expected is not None:
        # The arrival takes its own locks (the car's merge and stay locks, then every order the
        # stay will hold in id order) and judges If-Match on the order as it stands after them.
        stays.receive_car(
            db, tenant_id=principal.tenant_id, order_id=order_id, expected_version=expected,
            actor_id=principal.user_id, data=data,
        )
    return _read(db, principal, order_id)


@router.get("/service-orders/{order_id}/vin/other-orders", response_model=list[VinOtherOrderRead])
def get_vin_other_orders(
    order_id: uuid.UUID,
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-862 PR-3b: the other orders of this car before its VIN — the list `alsoOrderIds` is judged
    against, sent back as `shownOrderIds` — by order number; empty once the order has its record."""

    return [
        VinOtherOrderRead(
            id=other.id,
            order_number=other.order_number,
            state=other.state,
            contact_label=other.contact_label,
            order_date=other.order_date,
            same_stay=other.same_stay,
        )
        for other in vin_arrival.other_orders_before_vin(db, tenant_id=principal.tenant_id, order_id=order_id)
    ]


@router.post("/service-orders/{order_id}/vin", response_model=ServiceOrderRead)
def enter_vin(
    order_id: uuid.UUID,
    body: VinEntry,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-862 (criterion 3) «VIN eintragen»: the car finds or gets its record in Vehicles, and the order
    and the other orders of that car the desk confirmed (`alsoOrderIds`), with their stays, point to it;
    a running stay joins the record's (check 23). KAN-942: its plate enters the group's register, source
    «Werkstatt, vor der VIN»; one current on another car is asked about first (409
    `plate_current_on_other_vehicle`, `VinEntry`)."""

    vin_arrival.enter_vin(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, order_id=order_id,
        expected_version=if_match, vin=body.vin, actor_id=principal.user_id,
        also_order_ids=body.also_order_ids, shown_order_ids=body.shown_order_ids,
        plate_answer=_plate_answer(body),
    )
    return _read(db, principal, order_id)


@router.get("/service-orders/{order_id}/vin-correction", response_model=VinCorrectionRead)
def get_vin_correction(
    order_id: uuid.UUID,
    principal: Principal = Depends(require_read(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-935: what «VIN korrigieren» opens with — the VIN the car carries now and the other orders the
    correction reaches, by order number, the list `shownOrderIds` sends back."""

    scope = vin_correction_car.correction_scope(db, tenant_id=principal.tenant_id, order_id=order_id)
    return VinCorrectionRead(
        vin=scope.vin,
        plate=scope.plate,
        orders=[VinCorrectionOrderRead(**dataclasses.asdict(other)) for other in scope.orders],
    )


@router.post("/service-orders/{order_id}/vin-correction", response_model=ServiceOrderRead)
def correct_vin(
    order_id: uuid.UUID,
    body: VinCorrectionCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-935 (ruling 234) «VIN korrigieren»: a VIN typed wrong on the order — the car's orders, its stay,
    its planner bookings and its mileages move to the car the corrected VIN names. While the car is in the
    house and none of its orders is ready for billing."""

    vin_correction.correct_vin(
        db, tenant_id=principal.tenant_id, order_id=order_id, expected_version=if_match, new_vin=body.new_vin,
        reason=body.reason, actor_id=principal.user_id, also_order_ids=body.also_order_ids,
        shown_order_ids=body.shown_order_ids,
    )
    return _read(db, principal, order_id)


# --- the car leaves (KAN-817) ---------------------------------------------------------------------


@router.post("/service-orders/{order_id}/handover", response_model=ServiceOrderRead, status_code=201)
def hand_over_car(
    order_id: uuid.UUID,
    body: HandoverCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """D12 «Fahrzeug übergeben» (table 3.4; checks 38-40, 42): the car leaves with every order of
    its stay. The one gate is `departure.py`'s; a technician has no write here (ruling 180)."""

    departure.hand_over(
        db, tenant_id=principal.tenant_id, group_id=principal.group_id, order_id=order_id,
        expected_version=if_match, actor_id=principal.user_id,
        data=departure.HandoverInput(
            taken_by=body.taken_by, taken_by_name=body.taken_by_name, key_handed_over=body.key_handed_over,
            mileage=body.mileage,
            payment=(
                departure.PaymentInput(amount=body.payment.amount, method=body.payment.method)
                if body.payment is not None
                else None
            ),
        ),
    )
    return _read(db, principal, order_id)


@router.post(
    "/service-orders/{order_id}/handover-payments/{payment_id}/corrections",
    response_model=ServiceOrderRead,
    status_code=201,
)
def correct_handover_payment(
    order_id: uuid.UUID,
    payment_id: uuid.UUID,
    body: PaymentCorrectionCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-1005 (ruling 210, check 52): a wrong payment entry of the handover is corrected by a new
    entry with a reason — amount, method, who took it (the signed-in user) and when. The entry itself
    is never changed (the database refuses it, ADR-276); an entry is corrected once (409
    `service_stay_payment_already_corrected`: correct the latest). Takes the order's If-Match; every
    order of the stay gets its history row."""

    departure.correct_payment(
        db, tenant_id=principal.tenant_id, order_id=order_id, payment_id=payment_id, expected_version=if_match,
        actor_id=principal.user_id,
        data=departure.PaymentCorrectionInput(amount=body.amount, method=body.method, reason=body.reason),
    )
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/cancelled-departure", response_model=ServiceOrderRead, status_code=201)
def record_cancelled_departure(
    order_id: uuid.UUID,
    body: CancelledDepartureCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """«Fahrzeug geht: festhalten» on a cancelled order whose car is still here (check 41)."""

    departure.record_cancelled_departure(
        db, tenant_id=principal.tenant_id, order_id=order_id, expected_version=if_match,
        actor_id=principal.user_id,
        data=departure.CancelledDepartureInput(taken_by_name=body.taken_by_name, departed_at=body.departed_at),
    )
    return _read(db, principal, order_id)


# --- the quality check (KAN-815) ------------------------------------------------------------------


@router.post("/service-orders/{order_id}/quality-checks", response_model=ServiceOrderRead, status_code=201)
def record_quality_check(
    order_id: uuid.UUID,
    body: QualityCheckCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """D10 «Qualitätskontrolle» (section 3.6, checks 32-34): passed, or not passed with a
    note. Somebody who clocked on the order checks it only with a reason, as a «Selbstkontrolle»
    (ruling 43 as amended by ruling 227, check 33)."""

    order = _locked(db, principal, order_id, if_match)
    quality_checks.record_check(
        db, order=order, actor_id=principal.user_id, passed=body.passed, note=body.note,
        self_check_reason=body.self_check_reason,
    )
    return _read(db, principal, order_id)


# --- the order in the planner (KAN-812) ------------------------------------------------------------


def _confirmed(items) -> list[ConfirmedWarning]:
    return [
        ConfirmedWarning(code=w.code, resource_id=w.resource_id, against_booking_id=w.against_booking_id)
        for w in items
    ]


@router.put("/service-orders/{order_id}/appointment/{kind}", response_model=ServiceOrderRead)
def set_appointment(
    order_id: uuid.UUID,
    body: AppointmentSet,
    kind: appointment.SlotKind = Path(description="drop_off | pick_up"),
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """Criterion 2 (decision 12): sets or moves the drop-off or the pick-up time; the slot
    in the planner moves with it, in the same step. Planning's refusal (409) and warnings
    (422 `planning_warnings_unconfirmed`, overruled by sending them back in
    `confirmedWarnings`) come back unchanged, and the order is untouched by them."""

    order = _locked(db, principal, order_id, if_match)
    appointment.set_time(
        db, order=order, kind=kind, at=body.at, resource_ids=body.resource_ids,
        confirmed_warnings=_confirmed(body.confirmed_warnings), actor_id=principal.user_id,
        session_factory=session_factory,
    )
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/jobs/{job_id}/bookings", response_model=ServiceOrderRead, status_code=201)
def book_work(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: WorkBookingCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """Criterion 1, PL3 «Einplanen»: work on the job, one workplace and the people picked,
    with the order's car as part of the booking (decision 17)."""

    order = _locked(db, principal, order_id, if_match)
    job = positions.get_job_or_404(db, order=order, job_id=job_id)
    order_work.book_work(
        db, order=order, job=job, workplace_id=body.workplace_id, person_ids=body.person_ids,
        starts_at=body.starts_at, ends_at=body.ends_at, confirmed_warnings=_confirmed(body.confirmed_warnings),
        actor_id=principal.user_id, session_factory=session_factory,
    )
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/no-show", response_model=ServiceOrderRead, status_code=201)
def mark_no_show(
    order_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """Criterion 4, D16 «Nicht erschienen» (decision 323, check 21): once the drop-off time
    has passed, only then; the order's bookings are released."""

    order = _locked(db, principal, order_id, if_match)
    appointment.mark_no_show(db, order=order, actor_id=principal.user_id, session_factory=session_factory)
    return _read(db, principal, order_id)


# --- jobs -------------------------------------------------------------------------------------


@router.post("/service-orders/{order_id}/jobs", response_model=ServiceOrderRead, status_code=201)
def add_job(
    order_id: uuid.UUID,
    body: JobCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    order = _locked(db, principal, order_id, if_match)
    positions.add_job(db, order=order, actor_id=principal.user_id, name=body.name,
                      billing_category=body.billing_category)
    return _read(db, principal, order_id)


@router.patch("/service-orders/{order_id}/jobs/{job_id}", response_model=ServiceOrderRead)
def rename_job(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: JobUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    order = _locked(db, principal, order_id, if_match)
    job = positions.get_job_or_404(db, order=order, job_id=job_id)
    positions.rename_job(db, order=order, job=job, actor_id=principal.user_id, name=body.name)
    return _read(db, principal, order_id)


@router.delete("/service-orders/{order_id}/jobs/{job_id}", response_model=ServiceOrderRead)
def delete_job(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    order = _locked(db, principal, order_id, if_match)
    job = positions.get_job_or_404(db, order=order, job_id=job_id)
    positions.delete_job(db, order=order, job=job, actor_id=principal.user_id, session_factory=session_factory)
    return _read(db, principal, order_id)


# --- positions ----------------------------------------------------------------------------------


@router.post("/service-orders/{order_id}/jobs/{job_id}/positions", response_model=ServiceOrderRead, status_code=201)
def add_position(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: PositionCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    order = _locked(db, principal, order_id, if_match)
    job = positions.get_job_or_404(db, order=order, job_id=job_id)
    _, refreshed = positions.add_position(
        db,
        order=order,
        job=job,
        actor_id=principal.user_id,
        kind=body.kind,
        data=positions.PositionInput(
            text=body.text,
            labour_category_id=body.labour_category_id,
            time=body.time,
            time_unit=body.time_unit,
            unit_price=body.unit_price,
            price_entered=body.price_entered,
            check_needed=body.check_needed,
            article_id=body.article_id,
            quantity=body.quantity,
        ),
        confirmed=body.confirm_while_clocked,
    )
    return _read_after(db, principal, order, refreshed)


@router.post(
    "/service-orders/{order_id}/jobs/{job_id}/service-packages", response_model=ServiceOrderRead, status_code=201
)
def add_service_package(
    order_id: uuid.UUID,
    job_id: uuid.UUID,
    body: JobPackageCopy,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """D13 «from the catalogue» (KAN-818, check 44): the package's positions copied into the job."""

    order = _locked(db, principal, order_id, if_match)
    job = positions.get_job_or_404(db, order=order, job_id=job_id)
    service_packages.copy_package_onto_job(
        db, order=order, job=job, package_id=body.service_package_id, actor_id=principal.user_id,
        confirmed=body.confirm_while_clocked,
    )
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/package-jobs", response_model=ServiceOrderRead, status_code=201)
def add_package_job(
    order_id: uuid.UUID,
    body: PackageJobCreate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    """KAN-1667 (the «Schnellwahl» and its search): a package put onto the order as a job of its own,
    the job and its positions in one write."""

    order = _locked(db, principal, order_id, if_match)
    service_packages.add_package_job(
        db, order=order, package_id=body.service_package_id, actor_id=principal.user_id
    )
    return _read(db, principal, order_id)


@router.patch("/service-orders/{order_id}/positions/{position_id}", response_model=ServiceOrderRead)
def change_position(
    order_id: uuid.UUID,
    position_id: uuid.UUID,
    body: PositionUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
):
    order = _locked(db, principal, order_id, if_match)
    position = positions.get_position_or_404(db, order=order, position_id=position_id)
    sent = body.model_fields_set
    positions.change_position(
        db,
        order=order,
        position=position,
        actor_id=principal.user_id,
        data=positions.PositionInput(
            text=body.text,
            labour_category_id=body.labour_category_id,
            time=body.time,
            time_unit=body.time_unit,
            unit_price=body.unit_price,
            price_entered=body.price_entered,
            check_needed=body.check_needed,
            quantity=body.quantity,
            quantity_set="quantity" in sent,
            category_set="labour_category_id" in sent,
            time_set="time" in sent,
            price_set="unit_price" in sent,
            entered_set="price_entered" in sent,
            unit_set="time_unit" in sent,
        ),
        confirmed=body.confirm_while_clocked,
    )
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/positions/{position_id}/done-for", response_model=ServiceOrderRead)
def mark_position_done_for(
    order_id: uuid.UUID,
    position_id: uuid.UUID,
    body: PositionDoneFor,
    background: BackgroundTasks,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """«Erledigt für» (KAN-1005; ruling 211, check 50): the desk marks a labour position done for
    a named technician, with a `reason`, as if he had tapped it — every clock on it ends (his
    own without asking; anybody else's, 409 `service_order_position_colleague_clocked` naming
    them until sent with `confirmWhileClocked`). The position shows his name, who recorded it,
    when and why; he is told. Refused while the VIN is missing (ruling 185), on a frozen order
    or a stopped job; a technician-only user is refused by the row. If-Match: the order's
    version. The job's last open labour position done ends its work in the planner (decision
    85) after the answer is sent."""

    reason = body.reason.strip()
    if not reason:
        raise UnprocessableEntityError(
            "Say why the position is marked done for him.", details={"reason": "service_order_position_reason_required"}
        )
    technician = get_active_user_acting_in(db, dealership_id=principal.tenant_id, user_id=body.user_id)
    if technician is None:
        raise UnprocessableEntityError(
            "This person does not work in this business.",
            details={"reason": "service_order_technician_not_acting", "field": "userId"},
        )
    recorder = get_active_user_acting_in(db, dealership_id=principal.tenant_id, user_id=principal.user_id)
    if recorder is None:
        raise ConflictError(
            "You do not work in this business, so you cannot record this here.",
            details={"reason": "service_order_desk_user_not_acting"},
        )
    order = _locked(db, principal, order_id, if_match)
    outcome = clocks.mark_done(
        db, order=order, position_id=position_id, actor_id=principal.user_id, confirmed=body.confirm_while_clocked,
        done_for=clocks.DoneFor(technician_id=body.user_id, reason=reason, recorded_by_label=recorder.label),
    )
    if outcome.work_end_id is not None:
        background.add_task(work_ends.carry_out, session_factory, [outcome.work_end_id])
    return _read(db, principal, order_id)


@router.delete("/service-orders/{order_id}/positions/{position_id}", response_model=ServiceOrderRead)
def delete_position(
    order_id: uuid.UUID,
    position_id: uuid.UUID,
    background: BackgroundTasks,
    confirm_while_clocked: bool = _CONFIRM,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_READ)),
    db: Session = Depends(get_db),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    """The job's last open labour position deleted, the rest done, ends the job's work in the
    planner like a «done» (KAN-876), after the answer is sent."""

    order = _locked(db, principal, order_id, if_match)
    position = positions.get_position_or_404(db, order=order, position_id=position_id)
    work_end_id = positions.delete_position(db, order=order, position=position, actor_id=principal.user_id,
                                            confirmed=confirm_while_clocked)
    if work_end_id is not None:
        background.add_task(work_ends.carry_out, session_factory, [work_end_id])
    return _read(db, principal, order_id)
