"""What Parts keeps about a supplier (KAN-963; slice 2, section 3.2; ADR-262 (2), ADR-267).

A supplier is a contact with the role «supplier» (decision 113) — for Parts a **business**
contact (ruling 199). Contact owns the role, the name and the address; this row holds what
only the parts store needs, per Betrieb: the number he knows us by (`account_number` — the
screen's «Unsere Kundennummer»; the API keeps «customer» for nothing, ADR-210), the address
of his shop (decision 112: the jump opens it in a new tab), the e-mail for orders, the usual
delivery time and tours, the text «order by» that heads his block in the list «to order»
(decision 138), and the two return periods in days (decisions 118, 170). No period: nothing
is marked (section 5).

**One row per Betrieb and contact, and the only place in Parts that holds the contact's id**
(ADR-267): `contact_id` with its label and stamp is the three-column pattern (rule 2), once.
Every other Parts table that names a supplier points at this row by a foreign key inside the
context — so one label is refreshed (`parts.supplier_labels`) and one row moves when
contacts merge (`parts.contact_merged`). The `(id, tenant_id)` unique constraint is the
target of those composite foreign keys: a row can only name a supplier of its own Betrieb.

The row exists from the first time Parts stores anything about the contact; a supplier
nobody has written anything about has none, and reads as empty.
"""

import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.parts.models.tenancy import PartsTenantMixin

LABEL_LENGTH = 200
ACCOUNT_NUMBER_LENGTH = 60
SHOP_URL_LENGTH = 500
ORDER_EMAIL_LENGTH = 254
NOTE_LENGTH = 300
# A period in whole days: only what cannot be meant is refused (ADR-267 (5)).
PERIOD_DAYS_MAXIMUM = 3650


class Supplier(PrimaryKeyMixin, PartsTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "parts_supplier"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_supplier_id_tenant_id"),
        # One row per Betrieb and contact — backs the service's check under the contact's lock.
        UniqueConstraint("tenant_id", "contact_id", name="uq_parts_supplier_tenant_contact"),
        CheckConstraint(
            f"return_days IS NULL OR (return_days >= 1 AND return_days <= {PERIOD_DAYS_MAXIMUM})",
            name="ck_parts_supplier_return_days",
        ),
        CheckConstraint(
            "old_parts_return_days IS NULL OR "
            f"(old_parts_return_days >= 1 AND old_parts_return_days <= {PERIOD_DAYS_MAXIMUM})",
            name="ck_parts_supplier_old_parts_return_days",
        ),
    )

    contact_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the contact context (Contact.id). No DB-level FK."
    )
    # The contact's name as Contact had it at the stamp; refreshed nightly, never typed here.
    contact_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    contact_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

    account_number: Mapped[str | None] = mapped_column(
        String(ACCOUNT_NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )
    # An absolute http(s) address, as typed (ADR-267 (5)); the API refuses anything else.
    shop_url: Mapped[str | None] = mapped_column(String(SHOP_URL_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    order_email: Mapped[str | None] = mapped_column(String(ORDER_EMAIL_LENGTH), nullable=True, info=IDENTIFIER_TEXT)
    # «Übliche Lieferzeit und Touren» and «Bestellen bis»: free text, as the garage says it.
    delivery_times: Mapped[str | None] = mapped_column(String(NOTE_LENGTH), nullable=True)
    order_cutoff: Mapped[str | None] = mapped_column(String(NOTE_LENGTH), nullable=True)
    return_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    old_parts_return_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
