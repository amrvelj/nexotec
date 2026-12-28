"""One-step trade-in (WP-8 PR-5, S-D18/ADR-064): records the trade-in car
on the deal and attaches an existing valid valuation or leaves the seller to
create one — all from a single call, never three separate screens.

**A trade-in never creates a vehicle-mdm record** (Anto, 2026-10-31 /
2026-11-01, KAN-189 options B then A; ADR-070 as amended, FR-S-08 amended).
A car enters the shared register when the Betrieb buys it: the trade-in
becomes a pipeline item at contract confirmation (S-D11/ADR-045), and its
purchase booking creates the record (ADR-103). Until then the deal keeps the
VIN (`trade_in_vin`) and only *links* the record vehicle-mdm already holds
for it (`vehicle.public.match_vehicle`, a read). No owner or keeper party is
allocated (Anto confirmed: the car shows on the contact's Vehicles tab once
it is bought). FR-S-08's "an existing valid valuation is offered before a new
one is made" finds the valuation by the linked record, else by the VIN
(`valuation.public.list_valid_valuations_for_vin`).

KAN-67 (ADR-083): a pending contract records its trade-in through the same
two functions — `deal` is an offer or a contract.

KAN-746 (Anto, 2026-11-19, option A; ADR-167 addendum): a pre-1981 car's
chassis number is taken too, as Stock's purchase booking takes it (KAN-535).
Its **configuration is the one carrier** of the number: it holds the make and
the first registration Stock buys the car under, so the deal's trade-in
configuration must carry the number — 422
`trade_in_chassis_number_requires_configuration` otherwise, before anything is
written. A chassis number never finds a vehicle-mdm record by itself (KAN-353).

KAN-1331: a trade-in without a valuation keeps the final offer typed for it
(`trade_in_value`, the only figure Sales stores of a manual one), and
`remove_trade_in` takes any trade-in off the deal again.

KAN-1621 (ADR-500): the car's first registration and km come with its
valuation (`_take_facts`), frozen on the deal for its documents and gone with
it. `bring_trade_in_facts_up_to_date` completes an unsigned deal that took its
valuation before the deal kept them.
"""

import dataclasses
import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.contact.public import get_contact_or_404
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.validators import (
    PRE_ISO_VIN_CUTOFF,
    is_chassis_number,
    is_chassis_number_spelling,
    is_valid_vin,
    normalise_vin,
)
from app.sales.models.contract import SalesContract
from app.sales.services.configuration_reference import (
    SLOT_TRADE_IN,
    publish_configuration_attached,
    publish_trade_in_vehicle_linked,
)
from app.sales.services.contract_deposit import require_deposit_within_payable
from app.sales.services.priced_deal import DealT, PricedDeal, has_trade_in, lock_editable, project, require_editable
from app.sales.services.valuation_carry import SessionFactory, commit_carrying
from app.valuation.public import (
    ValuationSummary,
    get_valuation_or_404,
    list_valid_valuations_for_vehicle,
    list_valid_valuations_for_vin,
)
from app.vehicle.public import get_configuration_for_host, match_vehicle

CHASSIS_NUMBER_REQUIRES_CONFIGURATION = "trade_in_chassis_number_requires_configuration"


@dataclasses.dataclass(frozen=True)
class _TradeInCar:
    """The trade-in car as the deal keeps it — plain data, never a row: its
    VIN, and the vehicle-mdm record that VIN already names, if any."""

    vin: str
    vehicle_id: uuid.UUID | None


def _resolve_trade_in_car(
    db: Session, *, vin: str | None, plate: str | None, canton: str | None, group_id: uuid.UUID
) -> _TradeInCar:
    if vin:
        normalised = normalise_vin(vin)
        if is_chassis_number(normalised):
            # KAN-746: never looked up by the number alone (KAN-353, ADR-070).
            return _TradeInCar(vin=normalised, vehicle_id=None)
        match = match_vehicle(db, vin=normalised, group_id=group_id)
        return _TradeInCar(vin=normalised, vehicle_id=match.vehicle.id if match.vehicle is not None else None)
    if plate:
        # KAN-467: the plate is looked up in the caller's group's register.
        # A plate names a car only through a record that already exists, so
        # it still needs a decisive match — a plate alone is no VIN.
        result = match_vehicle(db, plate=plate, canton=canton, group_id=group_id)
        if result.vehicle is not None and not result.requires_confirmation:
            return _TradeInCar(vin=result.vehicle.vin, vehicle_id=result.vehicle.id)
        raise ConflictError(
            "No decisive match for this plate — a trade-in vehicle needs a VIN "
            "(a plate alone names no car).",
            details={"plate": plate, "canton": canton},
        )
    raise ConflictError("A trade-in vehicle needs either a VIN or a plate+canton to resolve.")


def set_trade_in(
    db: Session,
    *,
    deal: DealT,
    group_id: uuid.UUID,
    vin: str | None,
    plate: str | None,
    canton: str | None,
    vehicle_label: str,
    contact_id: uuid.UUID | None,
    actor_id: uuid.UUID,
    final_offer: Decimal | None = None,
    final_offer_sent: bool = False,
    session_factory: SessionFactory | None = None,
) -> DealT:
    """`final_offer` is the seller's figure for a car without a valuation
    (KAN-1331); `final_offer_sent` tells «not sent», which leaves the figure as it is, from a null,
    which clears it."""

    require_editable(db, deal)
    version_seen = deal.version
    previous_valuation_id = deal.trade_in_valuation_id
    previous_vehicle_id = deal.trade_in_vehicle_id

    # KAN-99: the body's contact, if any, is resolved in the caller's group
    # (a contactId from another group is a 404). Since KAN-189 no party is
    # allocated for the trade-in car, so nothing else reads it.
    if contact_id is not None:
        get_contact_or_404(db, group_id, contact_id)

    car = _resolve_trade_in_car(db, vin=vin, plate=plate, canton=canton, group_id=group_id)

    # Every read above runs in the request's transaction and nothing commits
    # it any more (KAN-189 removed the vehicle resolution and the party
    # allocations, KAN-309's reason for re-locking) — the row lock the route
    # took still holds. Re-checked all the same: cheap, and it keeps the
    # version rule in one place.
    lock_editable(db, deal, version_seen=version_seen)

    existing = _offered_valuations(db, deal=deal, car=car)
    if is_chassis_number(car.vin):
        # KAN-746: the configuration the deal will carry — the offered
        # valuation's, else the one it already has — must carry the number.
        # Judged before anything is written.
        offered = existing[0].configuration_id if existing else None
        _require_configuration_carrying(
            db, tenant_id=deal.tenant_id, configuration_id=offered or deal.trade_in_configuration_id,
            number=car.vin, details={"field": "vin"},
        )

    if deal.trade_in_vin and normalise_vin(deal.trade_in_vin) != car.vin:
        # KAN-1331: another car starts without the figures of the one before. A chassis number
        # keeps the configuration just judged to carry it.
        _clear_figures(deal)
        if not is_chassis_number(car.vin):
            _clear_configuration(deal)

    deal.trade_in_vehicle_id = car.vehicle_id
    deal.trade_in_vin = car.vin
    deal.trade_in_label = vehicle_label

    if existing:
        _attach(db, deal, existing[0])
    elif deal.trade_in_valuation_id is None and final_offer_sent:
        # A valuation's own final offer always stands (S-D04); this one is typed.
        deal.trade_in_value = final_offer

    deal.updated_by = actor_id
    deal.version += 1
    _recompute_payable(deal)
    db.flush()
    if deal.trade_in_vehicle_id != previous_vehicle_id:
        publish_trade_in_vehicle_linked(db, deal=deal)  # KAN-1339
    project(db, deal)
    _commit(db, deal, previous_valuation_id=previous_valuation_id, actor_id=actor_id, session_factory=session_factory)
    db.refresh(deal)
    return deal


def remove_trade_in(
    db: Session, *, deal: DealT, actor_id: uuid.UUID, session_factory: SessionFactory | None = None
) -> DealT:
    """KAN-1331 — «Eintauschfahrzeug entfernen»: the deal names no trade-in car any more, carries
    no valuation and none of its figures, and the contact pays the full price. Refused like every
    other edit. The valuation itself is untouched; one a pending contract carried is released
    (`_commit`). Nothing to remove changes nothing."""

    require_editable(db, deal)
    if not has_trade_in(deal) and deal.trade_in_valuation_id is None and deal.trade_in_value is None:
        return deal
    previous_valuation_id = deal.trade_in_valuation_id
    before = {
        "tradeInVin": deal.trade_in_vin,
        "tradeInLabel": deal.trade_in_label,
        "tradeInValue": str(deal.trade_in_value) if deal.trade_in_value is not None else None,
        "tradeInValuationId": str(previous_valuation_id) if previous_valuation_id is not None else None,
    }

    deal.trade_in_vehicle_id = None
    deal.trade_in_vin = None
    deal.trade_in_label = None
    _clear_figures(deal)
    _clear_configuration(deal)

    deal.updated_by = actor_id
    deal.version += 1
    _recompute_payable(deal)
    db.flush()
    record_audit_event(
        db,
        entity_type="sales_contract" if isinstance(deal, SalesContract) else "sales_offer",
        entity_id=deal.id,
        tenant_id=deal.tenant_id,
        action="trade_in_removed",
        actor_id=actor_id,
        before=before,
        after=dict.fromkeys(before),
    )
    project(db, deal)
    _commit(db, deal, previous_valuation_id=previous_valuation_id, actor_id=actor_id, session_factory=session_factory)
    db.refresh(deal)
    return deal


def _clear_figures(deal: PricedDeal) -> None:
    """What a valuation or the seller said the trade-in car is worth, and the first registration
    and km that valuation holds."""

    deal.trade_in_valuation_id = None
    deal.trade_in_first_registration = None
    deal.trade_in_mileage = None
    deal.trade_in_value = None
    deal.trade_in_purchase_price = None


def _clear_configuration(deal: PricedDeal) -> None:
    deal.trade_in_configuration_id = None
    deal.trade_in_configuration_label_refreshed_at = None


def _offered_valuations(db: Session, *, deal: PricedDeal, car: _TradeInCar) -> list[ValuationSummary]:
    """FR-S-08: "an existing valid valuation is offered before a new one is
    made" — `set_trade_in` auto-attaches the newest valid one; a caller with
    multiple candidates chooses via attach_trade_in_valuation instead of
    relying on this default. By the linked record when there is one, else by
    the VIN (a car not yet in the register, KAN-189). Only a valuation naming
    a car a trade-in can take is offered (`_names_a_trade_in_car`; KAN-574,
    KAN-746); none found attaches nothing, the save goes on. Each lookup is
    filtered before the fallback (KAN-584): a record whose only valid
    valuations name no such car still falls through to the VIN lookup, so a
    valuation carrying the car's VIN but linking no record (KAN-449 A) is
    found."""

    def _offerable(valuations: list[ValuationSummary]) -> list[ValuationSummary]:
        return [valuation for valuation in valuations if _names_a_trade_in_car(valuation)]

    return (
        _offerable(list_valid_valuations_for_vehicle(db, tenant_id=deal.tenant_id, vehicle_id=car.vehicle_id))
        if car.vehicle_id is not None
        else []
    ) or _offerable(list_valid_valuations_for_vin(db, tenant_id=deal.tenant_id, vin=car.vin))


def _names_a_trade_in_car(valuation: ValuationSummary) -> bool:
    """A VIN (KAN-574), or a chassis number in its one spelling with the
    configuration that carries it (KAN-746)."""

    vin = _normalised(valuation.vehicle_vin)
    if is_valid_vin(vin):
        return True
    return vin is not None and is_chassis_number_spelling(vin) and valuation.configuration_id is not None


def _require_configuration_carrying(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID | None, number: str, details: dict[str, str]
) -> None:
    """KAN-746: 422 `trade_in_chassis_number_requires_configuration` unless
    the configuration carries `number` (in the one spelling) and a first
    registration before 1981 — what Stock's purchase booking needs to buy the
    car under its number (KAN-535, `chassis_number_requires_configuration`)."""

    if configuration_id is not None:
        configuration = get_configuration_for_host(db, tenant_id=tenant_id, configuration_id=configuration_id)
        registered = configuration.first_registration_date
        if (
            configuration.vin is not None
            and normalise_vin(configuration.vin) == number
            and registered is not None
            and registered < PRE_ISO_VIN_CUTOFF
        ):
            return
    raise UnprocessableEntityError(
        "A car with a chassis number instead of a VIN is taken in trade with its configuration: value it with "
        "the configurator («Identifizieren und bewerten»), which records the chassis number, the make and the "
        "first registration.",
        details={**details, "reason": CHASSIS_NUMBER_REQUIRES_CONFIGURATION},
    )


def attach_trade_in_valuation(
    db: Session,
    *,
    deal: DealT,
    valuation_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    session_factory: SessionFactory | None = None,
) -> DealT:
    """Explicit attach — used when the seller picks a specific valuation
    from the list FR-S-08 shows (rather than set_trade_in's own single-
    candidate default), or after creating a brand new one via
    app.valuation.public. A read-only reference (S-D04): only the id and
    final_offer are copied, never the valuation's own inputs/deductibles.

    KAN-67: refused like every other edit once the deal is no longer
    editable — a signed contract's valuation and payable are frozen with
    the rest of it (and its valuation is already stamped used), and an offer
    that left draft is no longer edited either.
    """

    require_editable(db, deal)
    previous_valuation_id = deal.trade_in_valuation_id
    previous_vehicle_id = deal.trade_in_vehicle_id

    valuation = get_valuation_or_404(db, deal.tenant_id, valuation_id)
    # KAN-574 (Anto, 2026-11-07, option A): a trade-in is a car, and older
    # valuations without a VIN (written before VIN, make and model became
    # required) are refused as trade-ins — whatever the deal already names and
    # whether or not the valuation has a configuration — before anything is
    # written. KAN-746 (Anto, option A): a pre-1981 chassis number is taken
    # when the valuation's configuration carries it; without one it is
    # refused with its own reason, since Stock could not buy the car.
    stored = _normalised(valuation.vehicle_vin)
    if stored is not None and not is_valid_vin(stored) and is_chassis_number_spelling(stored):
        _require_configuration_carrying(
            db, tenant_id=deal.tenant_id, configuration_id=valuation.configuration_id, number=stored,
            details={"valuationId": str(valuation.id)},
        )
    elif not is_valid_vin(stored):
        raise UnprocessableEntityError(
            f"Valuation {valuation.valuation_number} names no car a trade-in can take: it has no VIN.",
            details={"reason": "trade_in_valuation_names_no_car", "valuationId": str(valuation.id)},
        )
    if _values_another_car(deal, valuation):
        # KAN-1786: a deal that names its trade-in car keeps it (`_attach`), so a valuation of
        # another car would lower the price by the value of a car nobody hands over. Refused
        # before anything is written; «Ändern» on the trade-in names the other car first.
        raise ConflictError(
            f"Valuation {valuation.valuation_number} values another car than this deal's trade-in.",
            details={"reason": TRADE_IN_VALUATION_OTHER_CAR, "valuationId": str(valuation.id)},
        )
    _attach(db, deal, valuation)
    deal.updated_by = actor_id
    deal.version += 1
    _recompute_payable(deal)
    db.flush()
    if deal.trade_in_vehicle_id != previous_vehicle_id:
        publish_trade_in_vehicle_linked(db, deal=deal)  # KAN-1339
    project(db, deal)
    _commit(db, deal, previous_valuation_id=previous_valuation_id, actor_id=actor_id, session_factory=session_factory)
    db.refresh(deal)
    return deal


def _commit(
    db: Session,
    deal: PricedDeal,
    *,
    previous_valuation_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
    session_factory: SessionFactory | None,
) -> None:
    """KAN-631: a pending contract that starts carrying a valuation tells
    valuation before it commits, and frees the one it replaced after
    (`valuation_carry.commit_carrying`). An offer just commits."""

    if isinstance(deal, SalesContract):
        commit_carrying(
            db, contract=deal, previous_valuation_id=previous_valuation_id, actor_id=actor_id,
            session_factory=session_factory,
        )
    else:
        db.commit()


TRADE_IN_VALUATION_OTHER_CAR = "trade_in_valuation_other_car"


def _values_another_car(deal: PricedDeal, valuation: ValuationSummary) -> bool:
    """KAN-1786: the deal already names its trade-in car and the valuation names another — neither
    the same configuration, nor the same vehicle record, nor the same VIN (compared normalised). A
    deal naming no car yet takes the valuation's (KAN-569)."""

    deal_vin = _normalised(deal.trade_in_vin)
    if deal.trade_in_vehicle_id is None and not deal_vin:
        return False
    if valuation.configuration_id is not None and valuation.configuration_id == deal.trade_in_configuration_id:
        return False
    if deal.trade_in_vehicle_id is not None and valuation.vehicle_id == deal.trade_in_vehicle_id:
        return False
    return _normalised(valuation.vehicle_vin) != deal_vin


def _attach(db: Session, deal: PricedDeal, valuation: ValuationSummary) -> None:
    deal.trade_in_valuation_id = valuation.id
    if valuation.configuration_id is not None:
        if deal.trade_in_configuration_id != valuation.configuration_id:
            # KAN-270: vehicle keeps a configuration a host took for good.
            publish_configuration_attached(
                db, deal=deal, configuration_id=valuation.configuration_id, slot=SLOT_TRADE_IN
            )
        # C-F (KAN-10, FR-C-12 carve-out) — a trade-in captured through the
        # valuation path in `record` mode: the offer carries the
        # valuation's configuration forward, and where no vehicle-mdm record
        # was resolved (ADR-070: the valuation path never writes one), the
        # valuation's own vehicle fields label the trade-in.
        deal.trade_in_configuration_id = valuation.configuration_id
        deal.trade_in_configuration_label_refreshed_at = utcnow()
        if deal.trade_in_vehicle_id is None:
            deal.trade_in_label = valuation.configuration_label or deal.trade_in_label
            deal.trade_in_vin = _normalised(valuation.vehicle_vin)
            deal.trade_in_vehicle_id = valuation.vehicle_id
    elif deal.trade_in_vehicle_id is None and not deal.trade_in_vin and is_valid_vin(_normalised(valuation.vehicle_vin)):
        # KAN-569: a valuation made without a configuration names its car by
        # the VIN it stored (and the record it linked, KAN-189). Attached to a
        # deal with no trade-in car yet — «Offerte aus dieser Bewertung
        # erstellen» — that car becomes the trade-in, as a VIN trade-in
        # (`set_trade_in`) would make it: without it the deal carried the
        # valuation's value but no car, `has_trade_in` was false, and the
        # confirmation took no car into the pipeline. A deal that already
        # names its trade-in car keeps it. Every caller has already refused a
        # valuation without a VIN (KAN-574); the check stays so this branch
        # never copies a chassis number (KAN-353): one is taken only with its
        # configuration (KAN-746), the branch above. The label is never empty — the
        # confirmation publishes it and Stock names the pipeline item by it —
        # so a valuation without make or model is named by its VIN.
        deal.trade_in_vin = _normalised(valuation.vehicle_vin)
        deal.trade_in_vehicle_id = valuation.vehicle_id
        deal.trade_in_label = _valuation_vehicle_label(valuation) or deal.trade_in_label or deal.trade_in_vin
    deal.trade_in_value = valuation.final_offer
    # Seller-adjustable afterward (S-D04) — defaults to the valuation's own
    # figure, not force-kept in sync with it.
    if deal.trade_in_purchase_price is None:
        deal.trade_in_purchase_price = valuation.final_offer
    _take_facts(deal, valuation)


def _take_facts(deal: PricedDeal, valuation: ValuationSummary) -> None:
    """KAN-1621: the first registration and km the valuation was made at, for the documents. Only
    of the deal's own car, by VIN or record: a deal from before KAN-1786 may hold the valuation of
    another (and its configuration), and one car's VIN never stands beside another's mileage."""

    same_car = _normalised(valuation.vehicle_vin) == _normalised(deal.trade_in_vin) or (
        valuation.vehicle_id is not None and valuation.vehicle_id == deal.trade_in_vehicle_id
    )
    deal.trade_in_first_registration = valuation.vehicle_first_registration if same_car else None
    deal.trade_in_mileage = valuation.mileage if same_car else None


def bring_trade_in_facts_up_to_date(db: Session, *, deal: PricedDeal) -> None:
    """Completes an unsigned deal that took its valuation before KAN-1621, when it is printed and
    at signing (`car_facts.bring_car_facts_up_to_date` does the sold car's); the caller holds the
    deal's row lock, decides that the deal is unsigned, and commits. No version bump. A valuation
    is never edited (ADR-066), so what it says now is what it said when it was attached."""

    held = deal.trade_in_first_registration is not None or deal.trade_in_mileage is not None
    if deal.trade_in_valuation_id is None or held:
        return
    try:
        valuation = get_valuation_or_404(db, deal.tenant_id, deal.trade_in_valuation_id)
    except NotFoundError:
        # A dangling id is the nightly reference check's to report; the car prints by its name.
        return
    _take_facts(deal, valuation)
    db.flush()


def _normalised(vin: str | None) -> str | None:
    """A valuation's stored VIN in the one spelling (a row written before
    KAN-331 may hold another), so server and screen judge it alike."""

    return normalise_vin(vin) if vin else None


def _valuation_vehicle_label(valuation: ValuationSummary) -> str | None:
    """«Make Model Trim» as the valuation recorded them, or None."""

    parts = [part.strip() for part in (valuation.vehicle_make, valuation.vehicle_model, valuation.vehicle_trim) if part]
    label = " ".join(part for part in parts if part)
    return label[:200] or None


def _recompute_payable(deal: PricedDeal) -> None:
    """Refuses a trade-in that leaves a contract's deposit above «Zu bezahlen» (KAN-1376), before
    the caller commits anything."""

    if deal.gross_price is None:
        deal.payable = None
    else:
        deal.payable = deal.gross_price - (deal.trade_in_value or Decimal(0))
    require_deposit_within_payable(deal)
