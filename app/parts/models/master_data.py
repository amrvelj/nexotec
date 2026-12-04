"""The Betrieb's parts master data (KAN-963; Aftersales build slice 2, section 5): units,
article groups and reasons. Each is a name typed once, with optional translations (ruling
176), and a place in its list (`sort_order`). Nexotec ships no figure here: a markup is the
Betrieb's own.

- **Unit** (`parts_unit`): «takes decimals» says whether a quantity in it may be a fraction
  (decision 189: pieces and sets do not; litres, grams and metres do). The five units of the
  starting set (ruling 196) carry their `seed_code`; a unit the Betrieb added has none. The
  code is kept when the Betrieb renames the unit — it says where the row came from, nothing
  reads it to decide anything.
- **Article group** (`parts_article_group`): a markup in percent on the purchase price (none:
  that source of a sales price is skipped, section 3.1), and the ticks «may be added without
  asking» (ruling 85) and «paarweise» (decision 215). Stored here; the limit and the order
  read them from ticket 2 on.
- **Reason** (`parts_reason`): one list per kind — a return, a stock correction, closing the
  rest of a purchase, a write-off. An empty list means the reason is typed.

The `(id, tenant_id)` unique constraints are the targets of the article's composite foreign
keys: an article can only name a unit and a group of its own Betrieb.
"""

import enum
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.db import Base
from app.parts.models.tenancy import PartsTenantMixin

NAME_LENGTH = 100
SEED_CODE_LENGTH = 64
# A markup in percent: 0 to 9999.99, two decimals.
MARKUP_MAXIMUM = Decimal("9999.99")


class ReasonKind(str, enum.Enum):
    """What a reason is given for (section 5)."""

    RETURN = "return"
    STOCK_CORRECTION = "stock_correction"
    CLOSE_REST = "close_rest"
    WRITE_OFF = "write_off"


class Unit(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_unit"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_unit_id_tenant_id"),
        # A name once per list, case ignored — backs the service's check under the lock.
        Index("uq_parts_unit_tenant_name", "tenant_id", text("lower(name)"), unique=True),
        Index(
            "uq_parts_unit_tenant_seed_code",
            "tenant_id",
            "seed_code",
            unique=True,
            postgresql_where=text("seed_code IS NOT NULL"),
            sqlite_where=text("seed_code IS NOT NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    # {"fr": …, "it": …} — only the languages translated (ruling 176).
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    takes_decimals: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    seed_code: Mapped[str | None] = mapped_column(String(SEED_CODE_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))


class ArticleGroup(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_article_group"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_article_group_id_tenant_id"),
        Index("uq_parts_article_group_tenant_name", "tenant_id", text("lower(name)"), unique=True),
        CheckConstraint(
            "markup_percent IS NULL OR (markup_percent >= 0 AND markup_percent <= 9999.99)",
            name="ck_parts_article_group_markup_percent",
        ),
    )

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # On the purchase price (always net, ruling 189). None: no markup — that source is skipped.
    markup_percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    may_add_without_asking: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    pairwise: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))


class Reason(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_reason"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_reason_id_tenant_id"),
        # One list per kind: the same name may stand in two kinds' lists.
        Index("uq_parts_reason_tenant_kind_name", "tenant_id", "kind", text("lower(name)"), unique=True),
    )

    kind: Mapped[ReasonKind] = mapped_column(StoredEnum(ReasonKind, length=24), nullable=False)
    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
