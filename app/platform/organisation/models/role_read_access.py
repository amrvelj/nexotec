"""role_read_access (KAN-872, ADR-348): what a role may read is the Betrieb's setting.

One row per (Betrieb, role, module) the dealer manager has set in Dealer Administration
(A-RULE-0): «darf lesen» (`may_read`) and «mit Preisen» (`with_prices`). No row means the
default — today's matrix, and for the technician KAN-869's interim rule
(`app.core.permissions.default_read_setting`). The gate reads the rows through the reader this
context registers (`services/role_read_access.py`); core never imports them.

Kontakte and Fahrzeuge are always readable (Q3 A) and platform staff pass every gate, so neither
can be stored: the two CHECKs hold that whatever writes the table. «Mit Preisen» without «darf
lesen» is no state. Both sides are platform-owned, so the dealership FK is a real one.
"""

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.auth import AccessRole
from app.core.base import PrimaryKeyMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.permissions import ReadModule
from app.core.types import GUID
from app.db import Base


class RoleReadAccess(PrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "role_read_access"
    __table_args__ = (
        UniqueConstraint("dealership_id", "role", "module", name="uq_role_read_access_dealership_id_role_module"),
        CheckConstraint("module NOT IN ('contacts', 'vehicles')", name="ck_role_read_access_module_configurable"),
        CheckConstraint("role <> 'platform_admin'", name="ck_role_read_access_role_functional"),
        CheckConstraint("may_read OR NOT with_prices", name="ck_role_read_access_prices_need_read"),
    )

    dealership_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("dealership.id"), nullable=False, index=True)
    role: Mapped[AccessRole] = mapped_column(StoredEnum(AccessRole, length=32), nullable=False)
    module: Mapped[ReadModule] = mapped_column(StoredEnum(ReadModule, length=16), nullable=False)
    may_read: Mapped[bool] = mapped_column(Boolean, nullable=False)
    with_prices: Mapped[bool] = mapped_column(Boolean, nullable=False)
