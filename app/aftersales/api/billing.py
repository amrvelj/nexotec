"""«Rechnungsbereit» (KAN-816; D11 on the page «Abschluss», KAN-1266; section 3.7).

The desk's row `service_orders` (the role `aftersales`, the manager; a technician has none of
it, ruling 180, check 42). Every write takes the order's If-Match and moves its version (the
order is the aggregate, ADR-224); the read carries the version to send.
"""

from __future__ import annotations

import uuid
from typing import cast

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.aftersales.models.service_billing import TimeToBillChoice
from app.aftersales.models.service_order import ServiceOrderState
from app.aftersales.schemas.billing import (
    AddressKind,
    BillingAddressRead,
    BillingFindingRead,
    BillingPackageRead,
    BillingPackageVersionRead,
    BillingRead,
    BillingTakeBack,
    BillingTakenBackRead,
    BillingTermsUpdate,
    BillingTotalsRead,
    BillingVatLineRead,
    PaymentTermsRead,
    TimeToBillChoose,
    TimeToBillChosenRead,
    TimeToBillRead,
)
from app.aftersales.services import billing, billing_package
from app.aftersales.services.service_order import get_order_or_404
from app.core.auth import Principal
from app.core.concurrency import check_version, require_if_match
from app.core.idempotent_route import IdempotentRoute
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
from app.db import get_db
from app.platform.public import get_group_display_labels

router = APIRouter(
    tags=["aftersales"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

_DESK = "service_orders"


def _finding(f: billing.Finding) -> BillingFindingRead:
    return BillingFindingRead(reason=f.code, message=f.message, job_ids=list(f.job_ids), position_ids=list(f.position_ids))


# KAN-964 PR-4 (section 3.19, ruling 198; checks 152, 153): a line's cost is shown only with «see
# purchase prices and cost»; the package keeps it whoever reads (Finance's hand-over, ADR-278 (4)).
_COST_KEYS = ("unitCost", "cost", "costMissing")


def _package_read(db: Session, principal: Principal, package) -> BillingPackageRead:
    payload = billing_package.package_payload(package)
    sees_cost = may_read(
        "parts_purchase_prices",
        roles=principal.roles,
        is_dealer_manager=principal.is_dealer_manager,
        settings=read_settings_of(db, principal),
    )
    if not sees_cost:
        payload["lines"] = [{**line, **{key: None for key in _COST_KEYS if key in line}} for line in payload["lines"]]
    return BillingPackageRead.model_validate(payload)


def _read(db: Session, principal: Principal, order_id: uuid.UUID) -> BillingRead:
    order = get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id)
    facts = billing.facts_of(db, order=order, group_id=principal.group_id)
    versions = billing_package.packages_of(db, order.id)
    withdrawals = billing_package.withdrawals_of(db, order.id) if versions else {}
    invoices = billing_package.invoices_of(db, order.id) if versions else {}
    # KAN-964: the package shown is the one in force — the latest, while the order is ready for
    # billing; a version taken back is listed among `packageVersions` only.
    ready = order.state is ServiceOrderState.READY_FOR_BILLING
    package = versions[-1] if ready and versions else None
    made_by = _labels(db, principal, order, {v.made_by for v in versions})
    totals = facts.totals
    terms = facts.terms
    return BillingRead(
        order_id=order.id,
        version=order.version,
        ready_for_billing=ready,
        stops=[_finding(f) for f in facts.review.stops],
        warnings=[_finding(f) for f in facts.review.warnings],
        times=[
            TimeToBillRead(
                position_id=t.position.id,
                job_id=t.job.id,
                job_name=t.job.name,
                job_addition_number=t.job.addition_number,
                text=t.position.text,
                done=t.position.done_at is not None,
                time_unit=t.position.time_unit,
                offered_minutes=t.offered,
                counted_minutes=t.counted,
                counted_before_fail_minutes=t.counted_before_fail,
                proposal_counted_minutes=t.proposal_counted,
                proposal_counted_before_fail_minutes=t.proposal_counted_before_fail,
                chosen=None
                if t.chosen is None
                else TimeToBillChosenRead(
                    choice=t.chosen.choice, minutes=t.chosen.minutes, chosen_at=t.chosen.chosen_at,
                    chosen_by=t.chosen.chosen_by,
                ),
            )
            for t in facts.times
        ],
        step_minutes=facts.step_minutes,
        totals=None
        if totals is None
        else BillingTotalsRead(
            net=totals.net,
            vat_lines=[BillingVatLineRead(rate=v.rate, net=v.net, vat=v.vat) for v in totals.vat_lines],
            vat=totals.vat,
            total=totals.total,
            rounding=totals.rounding,
            rounded_total=totals.rounded_total,
        ),
        cost_ceiling=order.cost_ceiling,
        payment_terms=PaymentTermsRead(
            code=terms.code, days=terms.days, source=terms.source, locked=terms.locked,
            contact_code=terms.contact_code, order_code=terms.order_code,
        ),
        invoice_recipient_address=None if facts.address is None
        else BillingAddressRead.model_validate(facts.address.as_dict()),
        package=None if package is None else _package_read(db, principal, package),
        package_versions=[
            BillingPackageVersionRead(
                package_id=v.id, version=v.version_number, made_at=v.made_at, made_by_label=made_by.get(v.made_by),
                rounded_total=v.rounded_total, invoiced=v.id in invoices,
                work_date=v.work_date, invoice_recipient_label=v.invoice_recipient_label,
                invoice_recipient_address_kind=cast(AddressKind | None, v.invoice_recipient_address_kind),
                invoice_recipient_address=None if v.invoice_recipient_address is None
                else BillingAddressRead.model_validate(v.invoice_recipient_address),
                vehicle_vin=v.vehicle_vin, vehicle_plate=v.vehicle_plate,
                vehicle_plate_recorded=v.vehicle_plate_recorded, vehicle_mileage=v.vehicle_mileage,
                taken_back=None if v.id not in withdrawals else BillingTakenBackRead(
                    reason=withdrawals[v.id].reason, taken_back_at=withdrawals[v.id].withdrawn_at,
                    taken_back_by_label=withdrawals[v.id].withdrawn_by_label,
                ),
            )
            for v in versions
        ],
    )


def _labels(db: Session, principal: Principal, order, user_ids: set[uuid.UUID]) -> dict:
    if not user_ids:
        return {}
    _, users = get_group_display_labels(
        db, group_id=principal.group_id, dealership_id=order.tenant_id, dealership_ids=set(), user_ids=user_ids
    )
    return users


def _locked(db: Session, principal: Principal, order_id: uuid.UUID, if_match: int):
    order = get_order_or_404(db, tenant_id=principal.tenant_id, order_id=order_id, lock=True)
    check_version(order.version, if_match, entity_name="Service order")
    return order


@router.get("/service-orders/{order_id}/billing", response_model=BillingRead)
def get_billing(
    order_id: uuid.UUID,
    principal: Principal = Depends(require_read(_DESK)),
    db: Session = Depends(get_db),
):
    """D11: every stop and every warning at once, the time to bill per position by time, the
    customer's total (check 14: the package's, from the same function), the terms, the cost
    ceiling; the package once made."""

    return _read(db, principal, order_id)


@router.put("/service-orders/{order_id}/positions/{position_id}/time-to-bill", response_model=BillingRead)
def choose_time_to_bill(
    order_id: uuid.UUID,
    position_id: uuid.UUID,
    body: TimeToBillChoose,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """Table 3.3 (check 43): the counted time or the counted time before the failed check —
    each rounded up to O17's step —, the offered time, or a typed `minutes`. 409
    `service_order_time_to_bill_chosen` while a choice stands, unless `replace` says that this one
    takes its place: one transaction, so either the new choice stands or the old one (KAN-1653)."""

    order = _locked(db, principal, order_id, if_match)
    billing.choose_time(
        db, order=order, position_id=position_id, choice=TimeToBillChoice(body.choice),
        typed_minutes=body.minutes, actor_id=principal.user_id, replace=body.replace,
    )
    return _read(db, principal, order_id)


@router.delete("/service-orders/{order_id}/positions/{position_id}/time-to-bill", response_model=BillingRead)
def reopen_time_to_bill(
    order_id: uuid.UUID,
    position_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """Table 3.3: the choice is reopened; the history keeps it."""

    order = _locked(db, principal, order_id, if_match)
    billing.reopen_time(db, order=order, position_id=position_id, actor_id=principal.user_id)
    return _read(db, principal, order_id)


@router.patch("/service-orders/{order_id}/billing-terms", response_model=BillingRead)
def change_billing_terms(
    order_id: uuid.UUID,
    body: BillingTermsUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """The cost ceiling «Kostendach» and the payment terms of the order. 409
    `service_order_payment_terms_locked` with a Kreditsperre (check 38)."""

    order = _locked(db, principal, order_id, if_match)
    sent = body.model_fields_set
    billing.change_terms(
        db, order=order, group_id=principal.group_id, actor_id=principal.user_id,
        cost_ceiling=body.cost_ceiling, cost_ceiling_set="cost_ceiling" in sent,
        terms=body.payment_terms, terms_set="payment_terms" in sent,
    )
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/ready-for-billing", response_model=BillingRead, status_code=201)
def make_ready_for_billing(
    order_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """«Rechnungsbereit» (check 35): 409 `service_order_not_ready_for_billing` listing every
    open stop (`details.stops`, each with its reason and sentence); else the package is made,
    the order frozen (check 37) and `aftersales.service_order.ready_for_billing` stated."""

    order = _locked(db, principal, order_id, if_match)
    billing.make_ready_for_billing(db, order=order, group_id=principal.group_id, actor_id=principal.user_id)
    return _read(db, principal, order_id)


@router.post("/service-orders/{order_id}/ready-for-billing/take-back", response_model=BillingRead)
def take_back_ready_for_billing(
    order_id: uuid.UUID,
    body: BillingTakeBack,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_DESK)),
    db: Session = Depends(get_db),
):
    """«Rechnungsbereit zurücknehmen» (KAN-964; ruling 207, check 53): the order is accepted again
    and can be changed; the package stays as its version, marked taken back; the next
    «Rechnungsbereit» makes the next version. Always with a `reason`. 409
    `service_order_not_released_for_billing` when the order is not ready for billing,
    `service_order_billing_invoiced` once Finance issued an invoice from the version (only a credit
    note corrects then). Also after the car left: the handover stays. A technician has no row
    (403). If-Match: the order's version."""

    order = _locked(db, principal, order_id, if_match)
    billing.take_back(db, order=order, actor_id=principal.user_id, reason=body.reason)
    return _read(db, principal, order_id)
