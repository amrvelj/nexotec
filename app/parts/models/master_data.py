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
  read them from KAN-964 on. The seven groups of the starting set (rulings 213, 219) carry
  their `seed_code` and are samples as the units are — with no markup and no tick while they
  are (ruling 219: names only). **One group is the default** (`is_default`): a new article
  proposes it; one per Betrieb at most, and one always while the Betrieb has groups (section
  10) — the service keeps that under the Betrieb's lock, the partial unique index backs the
  «at most».
- **Reason** (`parts_reason`): one list per kind — a return, a stock correction, closing the
  rest of a purchase, a write-off. An empty list means the reason is typed.

**A name stands once in its list, whatever its letter case** (for reasons: per kind). The
rule is kept on `name_key`, the name folded in Python (`fold_name`) and stored beside it, so it
is the same on every database — a database's own `lower()` folds «Ü» or not depending on the
ctype the instance was created with (`app/core/text_collation.py`). The model writes the key
whenever the name is set; the unique indexes stand on it.

The `(id, tenant_id)` unique constraints are the targets of the article's composite foreign
keys: an article can only name a unit and a group of its own Betrieb.
"""

import enum
import unicodedata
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
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.db import Base
from app.parts.models.tenancy import PartsTenantMixin

NAME_LENGTH = 100
# Folding can lengthen a name («ß» becomes «ss»; a few letters become three).
NAME_KEY_LENGTH = 3 * NAME_LENGTH
SEED_CODE_LENGTH = 64
# A markup in percent: 0 to 9999.99, two decimals.
MARKUP_MAXIMUM = Decimal("9999.99")


def fold_name(name: str) -> str:
    """A name as its list compares it: whitespace collapsed, composed, case folded. An accent
    still tells two names apart («Öl» is not «Ol»)."""

    composed = unicodedata.normalize("NFC", " ".join(name.split()))
    return unicodedata.normalize("NFC", composed.casefold())


class NamedEntryMixin:
    """The name of a list entry and the key its list compares."""

    name: Mapped[str] = mapped_column(String(NAME_LENGTH), nullable=False)
    name_key: Mapped[str] = mapped_column(String(NAME_KEY_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    # {"fr": …, "it": …} — only the languages translated (ruling 176).
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    @validates("name")
    def _keep_the_key(self, _attribute: str, value: str) -> str:
        self.name_key = fold_name(value)
        return value


class PartsReasonKind(str, enum.Enum):
    """What a reason is given for (section 5)."""

    RETURN = "return"
    STOCK_CORRECTION = "stock_correction"
    CLOSE_REST = "close_rest"
    WRITE_OFF = "write_off"


class Unit(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, NamedEntryMixin, Base):
    __tablename__ = "parts_unit"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_unit_id_tenant_id"),
        # A name once per list, case ignored — backs the service's check under the lock.
        Index("uq_parts_unit_tenant_name", "tenant_id", "name_key", unique=True),
        Index(
            "uq_parts_unit_tenant_seed_code",
            "tenant_id",
            "seed_code",
            unique=True,
            postgresql_where=text("seed_code IS NOT NULL"),
            sqlite_where=text("seed_code IS NOT NULL"),
        ),
        # Only an entry copied from Nexotec's starting set can be a sample (ruling 174).
        CheckConstraint("is_sample = false OR seed_code IS NOT NULL", name="ck_parts_unit_sample_has_seed"),
    )

    takes_decimals: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    seed_code: Mapped[str | None] = mapped_column(String(SEED_CODE_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    # A unit of the starting set is Nexotec's sample until the Betrieb changes or confirms it
    # (ruling 174; ADR-222). A sample's name follows the Betrieb's language (KAN-841).
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))


class ArticleGroup(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, NamedEntryMixin, Base):
    __tablename__ = "parts_article_group"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_article_group_id_tenant_id"),
        Index("uq_parts_article_group_tenant_name", "tenant_id", "name_key", unique=True),
        CheckConstraint(
            "markup_percent IS NULL OR (markup_percent >= 0 AND markup_percent <= 9999.99)",
            name="ck_parts_article_group_markup_percent",
        ),
        Index(
            "uq_parts_article_group_tenant_seed_code",
            "tenant_id",
            "seed_code",
            unique=True,
            postgresql_where=text("seed_code IS NOT NULL"),
            sqlite_where=text("seed_code IS NOT NULL"),
        ),
        # One default group per Betrieb at most (rulings 213, 219).
        Index(
            "uq_parts_article_group_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default"),
            sqlite_where=text("is_default"),
        ),
        CheckConstraint("is_sample = false OR seed_code IS NOT NULL", name="ck_parts_article_group_sample_has_seed"),
        CheckConstraint("default_chosen = false OR is_default", name="ck_parts_article_group_chosen_is_default"),
        # Ruling 219: Nexotec ships the names only — a sample has no markup and no tick; the
        # Betrieb's first change of either ends the sample.
        CheckConstraint(
            "is_sample = false OR (markup_percent IS NULL AND may_add_without_asking = false AND pairwise = false)",
            name="ck_parts_article_group_sample_has_no_figure",
        ),
    )

    # On the purchase price (always net, ruling 189). None: no markup — that source is skipped.
    markup_percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    may_add_without_asking: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    pairwise: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    seed_code: Mapped[str | None] = mapped_column(String(SEED_CODE_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    # A group of the starting set is Nexotec's sample until the Betrieb changes or confirms it
    # (ruling 174; ADR-222). A sample's name follows the Betrieb's language (KAN-841).
    is_sample: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # The group a new article proposes (rulings 213, 219).
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # The manager made it the default («Als Standard festlegen»). A default that only happened —
    # the Betrieb's first group — gives way to the starting set's «Ersatzteile»; a chosen one not.
    default_chosen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))


class Reason(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, NamedEntryMixin, Base):
    __tablename__ = "parts_reason"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_reason_id_tenant_id"),
        # One list per kind: the same name may stand in two kinds' lists.
        Index("uq_parts_reason_tenant_kind_name", "tenant_id", "kind", "name_key", unique=True),
    )

    kind: Mapped[PartsReasonKind] = mapped_column(StoredEnum(PartsReasonKind, length=24), nullable=False)
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default=text("0"))
