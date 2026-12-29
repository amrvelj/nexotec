"""A Betrieb's own deductions («Abzüge»), offered while valuing (KAN-1435; FR-V-19, FR-A-67).

A suggestion to tap, nothing more: a valuation copies the name and the amount into its own
`ValuationDeduction`, which never points back here, so changing or removing a row leaves every
valuation as it is. Tenant-private, as the valuations are (ADR-029)."""

from decimal import Decimal

from sqlalchemy import DECIMAL, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.db import Base


class ValuationDeductionPreset(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "valuation_deduction_preset"

    label: Mapped[str] = mapped_column(String(200), nullable=False)
    # Gross CHF; empty when the Betrieb decides the amount car by car.
    amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # 0..n-1 without a gap within the Betrieb, kept by `services/deduction_presets.py`.
    sort_index: Mapped[int] = mapped_column(Integer, nullable=False)
