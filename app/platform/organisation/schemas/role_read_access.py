"""What each role may read, per Betrieb (KAN-872, ADR-348)."""

import enum

from pydantic import Field, model_validator

from app.core.auth import AccessRole
from app.core.permissions import ReadModule
from app.core.schemas import CamelModel


class SettableReadRole(str, enum.Enum):
    """The roles a cell can be stored for: every functional role (`CONFIGURABLE_READ_ROLES`; a
    test holds the two equal). Platform staff pass every gate; the manager flag is no role."""

    SALES = "sales"
    AFTERSALES = "aftersales"
    PARTS = "parts"
    INVENTORY = "inventory"
    FINANCE = "finance"
    TECHNICIAN = "technician"
    AUDITOR = "auditor"


class SettableReadModule(str, enum.Enum):
    """The modules a cell can be stored for (`CONFIGURABLE_READ_MODULES`; a test holds the two
    equal): Kontakte and Fahrzeuge are always readable and take none."""

    STOCK = "stock"
    SALES = "sales"
    VALUATIONS = "valuations"
    WORKSHOP = "workshop"


class ReadAccessCellRead(CamelModel):
    role: AccessRole
    module: ReadModule
    may_read: bool = Field(
        description=(
            "«darf lesen»: stored, the role reads every route of the module; as a default, what the "
            "permission matrix gives it (see isPartial)."
        )
    )
    with_prices: bool = Field(
        description=(
            "«mit Preisen»: the module's private figures are shown. Without it they arrive as null "
            "(purchase price, cost, margin, commission, discount granted, valuations; ADR-370)."
        )
    )
    is_default: bool = Field(description="No value stored: the platform's default (today's permission matrix).")
    always_readable: bool = Field(description="Kontakte and Fahrzeuge: readable for every role, never switched off.")
    is_partial: bool = Field(
        description=(
            "A default that reads only part of the module, worked out from the permission matrix (today "
            "on Werkstatt: parts and the auditor). Storing «darf lesen» opens the whole module."
        )
    )
    is_fixed: bool = Field(
        description=(
            "The cell cannot be changed: finance reads every module with prices, Werkstatt in full "
            "(Anto, 24.12.2026). A PUT of another state is refused (422 finance_reads_every_figure)."
        ),
    )
    without_prices_available: bool = Field(
        description=(
            "Whether «darf lesen, ohne Preise» can be stored for this cell: only for a role that writes nothing in "
            "the module (else 422 read_without_prices_writer), never for a fixed or always readable one."
        ),
    )


class ReadAccessRead(CamelModel):
    """Every role × module of the Betrieb. The dealer manager is no row: he reads every module
    with prices."""

    items: list[ReadAccessCellRead]


class ReadAccessCellWrite(CamelModel):
    may_read: bool
    with_prices: bool

    @model_validator(mode="after")
    def _prices_need_read(self) -> "ReadAccessCellWrite":
        if self.with_prices and not self.may_read:
            raise ValueError("withPrices needs mayRead")
        return self
