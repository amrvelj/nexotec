"""The article (KAN-963; Aftersales build slice 2, section 3.1; ADR-261, ADR-267 (6)).

An article is what the garage buys and sells as a part: our number, a name, an article group
and a unit — the row has neither without being told (section 5: without an article group no
article can be created; the dialog proposes the Betrieb's default group, rulings 213 and
219). It is **without stock keeping** unless «keep on the shelf» is ticked (module
Parts; arrives with the article's shelf data), and **active** or **inactive**.

- **Our number** stands once per Betrieb, compared without case, dashes and spaces (decision
  204) — on `number_key`, folded in Python (`fold_number`) and stored beside the number, so
  the rule is the same on every database. The model keeps the key on every mapped write.
- **Manufacturer and manufacturer's number** are optional. Two articles with the same pair
  are a **double** (decision 94): a warning the request confirms, never a constraint — two
  such articles may exist. `manufacturer_key` and `manufacturer_number_key` are the pair as
  it is compared.
- **«In the house, is not ordered»** (ruling 192) is a tick on an article without stock
  keeping; the table refuses it on a stock article.
- **«New, not checked»** (decision 122): set when somebody who may not change articles
  creates one on demand; taken away by whoever may.
- **The purchase unit** (decisions 135, 210): a typed name and its content in stock units —
  a drum of oil, a bag of ten clips. Both or neither; a pack is more than one unit.
- **`search_text`** (decision 141; ADR-261 (5)): every searchable field folded by
  `fold_search` and joined by a space; the service rebuilds it on every write of the article
  or of one of its supplier numbers. Plain `LIKE` on it.

**A supplier's article number** (`parts_article_supplier_number`): one per article and
supplier, pointing at Parts' own supplier row (ADR-267 (1)) — never the contact's id again.

**Successor, alternatives, merge** (decisions 121 and 178; ruling 205; ADR-267 (6), (o)–(s)):
`replaced_by_article_id` is the one link from an old article to the one that replaces it;
`parts_article_alternative` holds a pair of articles that stand in for each other, stored once
(the lower id first) and read both ways; `merged_into_article_id` names the article another
was merged into — a merged article is inactive, is no longer listed, and its number finds the
one it was merged into.

The `(id, tenant_id)` unique constraint is the target of the composite foreign keys of the
tables that name an article: a row can only name an article of its own Betrieb.
"""

import datetime as dt
import enum
import unicodedata
import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    select,
    text,
)
from sqlalchemy.orm import Mapped, aliased, column_property, mapped_column, validates

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.text_fold import fold_name
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.parts.models.master_data import NAME_LENGTH as UNIT_NAME_LENGTH
from app.parts.models.master_data import ArticleGroup, Unit
from app.parts.models.tenancy import PartsTenantMixin

NUMBER_LENGTH = 60
ARTICLE_NAME_LENGTH = 200
MANUFACTURER_LENGTH = 100
# Folding can lengthen a text («ß» becomes «ss»; a few letters become three).
KEY_FACTOR = 3

# The hyphen-minus and the dashes people paste: hyphen, non-breaking hyphen, figure, en, em, bar, minus.
_DASHES = dict.fromkeys(map(ord, "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"))
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def fold_number(number: str) -> str:
    """A number as two numbers are compared (decision 204): without case, dashes and spaces."""

    return "".join(unicodedata.normalize("NFC", number).casefold().split()).translate(_DASHES)


def fold_search(value: str) -> str:
    """A text as the search compares it (decision 141): case, spaces, dots and dashes are
    ignored, «ü», «ä» and «ö» are «ue», «ae» and «oe», and an accent does not tell two words
    apart. One word comes out, whatever went in."""

    lowered = unicodedata.normalize("NFC", value).casefold().translate(_UMLAUTS)
    stripped = "".join(char for char in unicodedata.normalize("NFKD", lowered) if not unicodedata.combining(char))
    return "".join(stripped.split()).translate(_DASHES).replace(".", "")


class ArticleKind(str, enum.Enum):
    WITHOUT_STOCK = "without_stock"
    STOCK = "stock"


class Article(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_article"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_article_id_tenant_id"),
        # Our number once per Betrieb, as decision 204 compares it — backs the service's check.
        Index("uq_parts_article_tenant_number", "tenant_id", "number_key", unique=True),
        # The list's default sort (T2), and its keyset cursor: by number, as typed. An identifier
        # keeps byte order and a plain index (ADR-190).
        Index("ix_parts_article_tenant_number_sort", "tenant_id", "number", "id"),
        # The double of decision 94 is looked up by the manufacturer's number.
        Index("ix_parts_article_tenant_manufacturer_number", "tenant_id", "manufacturer_number_key"),
        ForeignKeyConstraint(
            ["article_group_id", "tenant_id"],
            ["parts_article_group.id", "parts_article_group.tenant_id"],
            name="fk_parts_article_article_group",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["unit_id", "tenant_id"],
            ["parts_unit.id", "parts_unit.tenant_id"],
            name="fk_parts_article_unit",
            ondelete="RESTRICT",
        ),
        # Ruling 192: a stock article cannot carry the tick.
        CheckConstraint("in_house = false OR kind = 'without_stock'", name="ck_parts_article_in_house_without_stock"),
        # A purchase unit is a name and a content, both or neither; a pack is more than one unit.
        CheckConstraint(
            "(purchase_unit_name IS NULL) = (purchase_unit_content IS NULL)",
            name="ck_parts_article_purchase_unit_whole",
        ),
        CheckConstraint(
            "purchase_unit_content IS NULL OR purchase_unit_content > 1",
            name="ck_parts_article_purchase_unit_content",
        ),
        ForeignKeyConstraint(
            ["replaced_by_article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_replaced_by",
        ),
        ForeignKeyConstraint(
            ["merged_into_article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_merged_into",
        ),
        # The two self-references take the default (NO ACTION, checked at the end of the statement),
        # not RESTRICT: an article is never deleted, and a statement removing a Betrieb's articles
        # together (a test's teardown on SQLite) must not trip over the order of the rows.
        CheckConstraint("replaced_by_article_id <> id", name="ck_parts_article_not_its_own_successor"),
        CheckConstraint("merged_into_article_id <> id", name="ck_parts_article_not_merged_into_itself"),
        CheckConstraint(
            "merged_into_article_id IS NULL OR is_active = false", name="ck_parts_article_merged_inactive"
        ),
    )

    number: Mapped[str] = mapped_column(String(NUMBER_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    number_key: Mapped[str] = mapped_column(String(KEY_FACTOR * NUMBER_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    name: Mapped[str] = mapped_column(String(ARTICLE_NAME_LENGTH), nullable=False)
    article_group_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    unit_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    kind: Mapped[ArticleKind] = mapped_column(
        StoredEnum(ArticleKind, length=16), nullable=False, default=ArticleKind.WITHOUT_STOCK
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    manufacturer: Mapped[str | None] = mapped_column(String(MANUFACTURER_LENGTH), nullable=True)
    manufacturer_key: Mapped[str | None] = mapped_column(
        String(KEY_FACTOR * MANUFACTURER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )
    manufacturer_number: Mapped[str | None] = mapped_column(String(NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    manufacturer_number_key: Mapped[str | None] = mapped_column(
        String(KEY_FACTOR * NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )

    in_house: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # «New, not checked» (decision 122).
    is_unchecked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    purchase_unit_name: Mapped[str | None] = mapped_column(String(UNIT_NAME_LENGTH), nullable=True)
    # In stock units, at the quantity's scale (ADR-261 (1)).
    purchase_unit_content: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)

    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="", info=IDENTIFIER_TEXT)

    # Decision 121: the article that replaces this one. Decision 178, ruling 205: the article this
    # one was merged into.
    replaced_by_article_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    merged_into_article_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)

    @validates("number")
    def _keep_the_number_key(self, _attribute: str, value: str) -> str:
        self.number_key = fold_number(value)
        return value

    @validates("manufacturer")
    def _keep_the_manufacturer_key(self, _attribute: str, value: str | None) -> str | None:
        self.manufacturer_key = fold_name(value) if value else None
        return value

    @validates("manufacturer_number")
    def _keep_the_manufacturer_number_key(self, _attribute: str, value: str | None) -> str | None:
        self.manufacturer_number_key = fold_number(value) if value else None
        return value


# The names the articles list shows, sorts and filters (T2): read where they live, never copied.
Article.article_group_name = column_property(  # type: ignore[attr-defined]
    select(ArticleGroup.name).where(ArticleGroup.id == Article.article_group_id).correlate_except(ArticleGroup).scalar_subquery()
)
Article.unit_name = column_property(  # type: ignore[attr-defined]
    select(Unit.name).where(Unit.id == Article.unit_id).correlate_except(Unit).scalar_subquery()
)

_Successor = aliased(Article)
Article.replaced_by_number = column_property(  # type: ignore[attr-defined]
    select(_Successor.number)
    .where(_Successor.id == Article.replaced_by_article_id)
    .correlate_except(_Successor)
    .scalar_subquery()
)


class ArticleAlternative(PrimaryKeyMixin, PartsTenantMixin, Base):
    """Two articles that stand in for each other (decision 121): stored once, the lower id
    first, and read both ways. Created and removed, never changed."""

    __tablename__ = "parts_article_alternative"
    __table_args__ = (
        UniqueConstraint("article_id", "other_article_id", name="uq_parts_article_alternative_pair"),
        ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_alternative_article",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["other_article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_alternative_other",
            ondelete="RESTRICT",
        ),
        CheckConstraint("article_id < other_article_id", name="ck_parts_article_alternative_stored_once"),
    )

    article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    other_article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)


class ArticleSupplierNumber(PrimaryKeyMixin, PartsTenantMixin, TimestampMixin, Base):
    """The number one supplier knows the article by. Part of the article: it changes with
    the article's version, never on its own."""

    __tablename__ = "parts_article_supplier_number"
    __table_args__ = (
        UniqueConstraint("article_id", "supplier_id", name="uq_parts_article_supplier_number_article_supplier"),
        ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_article_supplier_number_article",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["supplier_id", "tenant_id"],
            ["parts_supplier.id", "parts_supplier.tenant_id"],
            name="fk_parts_article_supplier_number_supplier",
            ondelete="RESTRICT",
        ),
    )

    article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    number: Mapped[str] = mapped_column(String(NUMBER_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
