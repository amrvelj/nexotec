"""«Rechnungsbereit» (KAN-816; D11 on the page «Abschluss», KAN-1266): the API shapes. camelCase JSON;
every decimal in a request is a decimal string (`DecimalStr`, KAN-827)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from app.aftersales.models.service_billing import PaymentTermsSource, TimeToBillChoice
from app.aftersales.models.service_order import LabourTimeUnit, OrderPaymentTerms
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr

# --- requests ---------------------------------------------------------------------------


class TimeToBillChoose(CamelModel):
    """Table 3.3: the advisor's choice; `minutes` only with `typed` (whole minutes or two decimals).
    `replace` is the caller's word that it takes the place of the choice standing (KAN-1653)."""

    choice: TimeToBillChoice
    minutes: DecimalStr | None = None
    replace: bool = False


class BillingTermsUpdate(CamelModel):
    """The order's cost ceiling «Kostendach» (CHF incl. VAT; null: none) and payment terms
    (null: read from the invoice recipient, else the Betrieb's default). A field left out
    stays as it is."""

    cost_ceiling: DecimalStr | None = Field(default=None, ge=0, le=Decimal("9999999999.99"), decimal_places=2)
    payment_terms: OrderPaymentTerms | None = None


# --- reads ------------------------------------------------------------------------------


class BillingFindingRead(CamelModel):
    reason: str
    message: str
    job_ids: list[uuid.UUID]
    position_ids: list[uuid.UUID]


class TimeToBillChosenRead(CamelModel):
    choice: TimeToBillChoice
    minutes: Decimal
    chosen_at: dt.datetime
    chosen_by: uuid.UUID


class TimeToBillRead(CamelModel):
    """A labour position by time of a billed job: what can be chosen, in minutes."""

    position_id: uuid.UUID
    job_id: uuid.UUID
    job_name: str
    # KAN-1104: n of an addition job «Ergänzung n» (ADR-332), else null.
    job_addition_number: int | None
    text: str
    done: bool
    time_unit: LabourTimeUnit | None
    offered_minutes: Decimal
    counted_minutes: Decimal
    # Null: no quality check of the order failed.
    counted_before_fail_minutes: Decimal | None
    proposal_counted_minutes: Decimal
    proposal_counted_before_fail_minutes: Decimal | None
    chosen: TimeToBillChosenRead | None


class BillingVatLineRead(CamelModel):
    rate: Decimal
    net: Decimal
    vat: Decimal


class BillingTotalsRead(CamelModel):
    net: Decimal
    vat_lines: list[BillingVatLineRead]
    vat: Decimal
    total: Decimal
    rounding: Decimal
    rounded_total: Decimal


class PaymentTermsRead(CamelModel):
    """Decision 74: the terms that apply, where they come from, and whether they are locked
    (a Kreditsperre). `code` or `days` (the Betrieb's default, «aus Betriebsvorgabe»)."""

    code: OrderPaymentTerms | None
    days: int | None
    source: PaymentTermsSource
    locked: bool
    contact_code: OrderPaymentTerms | None
    order_code: OrderPaymentTerms | None


# KAN-964 (D2 = A): which of the recipient's addresses the package kept; `none` → «keine Adresse».
AddressKind = Literal["billing", "domicile", "none"]


class BillingAddressRead(CamelModel):
    """The invoice recipient's postal address as the package kept it (KAN-964, D2 = A)."""

    kind: Literal["billing", "domicile"]
    street: str
    house_number: str
    line2: str | None
    postal_code: str
    locality: str
    canton: str | None
    country: str


class BillingPackageRead(CamelModel):
    """The package as it was made; never changed."""

    package_id: uuid.UUID
    # KAN-964: its version within the order, from 1.
    version: int
    payer: str
    made_at: dt.datetime
    made_by: uuid.UUID
    invoice_recipient_contact_id: uuid.UUID
    invoice_recipient_label: str
    lines: list[dict[str, Any]]
    vat_lines: list[BillingVatLineRead]
    net: Decimal
    vat: Decimal
    total: Decimal
    rounding: Decimal
    rounded_total: Decimal
    payment_terms: OrderPaymentTerms | None
    payment_terms_days: int | None
    payment_terms_source: PaymentTermsSource
    # KAN-964 criterion 7 (ADR-278 (4), check 54): as it was at «Rechnungsbereit». A version made
    # before has `contentsRecorded` false and the fields below null.
    contents_recorded: bool
    work_date: dt.date | None
    # `billing` / `domicile` (D2 = A), or `none`: the package says «keine Adresse».
    invoice_recipient_address_kind: AddressKind | None
    invoice_recipient_address: BillingAddressRead | None
    vehicle_id: uuid.UUID | None
    vehicle_vin: str | None
    # KAN-964 D4 = A: the car's current plate at «Rechnungsbereit»; null when it had none, or
    # when `vehicle_plate_recorded` is false (a version made before the plate was asked).
    vehicle_plate: str | None
    vehicle_plate_recorded: bool
    vehicle_mileage: int | None


class BillingTakenBackRead(CamelModel):
    """A version taken back (KAN-964, ruling 207): who (the name as it stood), when and why."""

    reason: str
    taken_back_at: dt.datetime
    taken_back_by_label: str


class BillingPackageVersionRead(CamelModel):
    """One version of the package as the order lists them (KAN-964, check 53): its number, when
    and by whom it was made, its total, whether it was taken back and whether Finance issued
    an invoice from it."""

    package_id: uuid.UUID
    version: int
    made_at: dt.datetime
    made_by_label: str | None
    rounded_total: Decimal
    taken_back: BillingTakenBackRead | None
    invoiced: bool
    # KAN-964 criterion 7: what the version kept (null on a version made before).
    work_date: dt.date | None
    invoice_recipient_label: str
    invoice_recipient_address_kind: AddressKind | None
    invoice_recipient_address: BillingAddressRead | None
    vehicle_vin: str | None
    # KAN-964 D4 = A: the car's current plate at «Rechnungsbereit»; null when it had none, or
    # when `vehicle_plate_recorded` is false (a version made before the plate was asked).
    vehicle_plate: str | None
    vehicle_plate_recorded: bool
    vehicle_mileage: int | None


class BillingTakeBack(CamelModel):
    """«Rechnungsbereit zurücknehmen» (KAN-964, ruling 207): why — always."""

    reason: str = Field(min_length=1, max_length=500)


class BillingRead(CamelModel):
    """D11 on the page «Abschluss» (KAN-1266): the review (every stop, every warning), the time to
    bill per position by time, the customer's total, the terms, the cost ceiling — and the package
    once the order is ready for billing. `version` is the order's (If-Match)."""

    order_id: uuid.UUID
    version: int
    ready_for_billing: bool
    stops: list[BillingFindingRead]
    warnings: list[BillingFindingRead]
    times: list[TimeToBillRead]
    step_minutes: int | None
    totals: BillingTotalsRead | None
    cost_ceiling: Decimal | None
    payment_terms: PaymentTermsRead
    # KAN-1266: where an invoice to the recipient goes today, the address the next package would
    # keep; none: no usable one (the review warns). A package made keeps its own.
    invoice_recipient_address: BillingAddressRead | None = None
    package: BillingPackageRead | None
    # KAN-964: every version of the package, oldest first; earlier ones stay visible.
    package_versions: list[BillingPackageVersionRead]
