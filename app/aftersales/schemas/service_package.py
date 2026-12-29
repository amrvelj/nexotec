"""The service catalogue's API shapes (KAN-818, S1 in Dealer Administration;
D13 «from the catalogue» on a job)."""

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import Field

from app.aftersales.models.service_order import LabourTimeUnit
from app.aftersales.models.service_package import PackagePositionKind
from app.aftersales.schemas.work_needs import NeedsRead, NeedsWrite
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr


class PackagePositionWrite(CamelModel):
    """One position as the manager typed it. `id` names a position the package
    holds: sent with the same time, it keeps the unit it was typed in."""

    id: uuid.UUID | None = None
    kind: PackagePositionKind
    text: str
    labour_category_id: uuid.UUID | None = None
    time: DecimalStr | None = None
    # The unit the time was typed in; refused when it is no longer the one in force.
    time_unit: LabourTimeUnit | None = None
    check_needed: bool = False
    # KAN-964 PR-6 (slice 2, 3.10): an article position's article and its quantity in the
    # article's unit (a decimal string, ADR-261). Its text may be empty: the article's name.
    article_id: uuid.UUID | None = None
    quantity: DecimalStr | None = None


class ServicePackageWrite(CamelModel):
    """A new package, or the whole package on a change (PUT with If-Match)."""

    name: str
    name_translations: dict[str, str] | None = None
    is_active: bool = True
    positions: list[PackagePositionWrite] = Field(default_factory=list, max_length=100)
    # KAN-1389 (slice 6, 3.1): what the package's work needs. Absent keeps what the package has
    # (the catalogue screen of today sends none); sent, it replaces all three.
    needs: NeedsWrite | None = None


class PackageTimeRead(CamelModel):
    quantity: Decimal
    unit: LabourTimeUnit
    work_units_per_hour: Decimal | None


class PackageArticleRead(CamelModel):
    """An article position's article (KAN-964 PR-6): Parts' copies, refreshed nightly, and the
    quantity in its unit. No price: the job prices it on the day (check 151)."""

    article_id: uuid.UUID
    number: str
    name: str
    quantity: Decimal
    # The article's unit now and whether it takes decimals (read from Parts); null when the article
    # is no longer the Betrieb's.
    unit_name: str | None = None
    unit_takes_decimals: bool | None = None
    # The article is inactive or merged now: the package still holds it, the job refuses it.
    article_active: bool = True


class PackagePositionRead(CamelModel):
    id: uuid.UUID
    sort_index: int
    kind: PackagePositionKind
    text: str
    labour_category_id: uuid.UUID | None
    labour_category_label: str | None
    time: PackageTimeRead | None
    check_needed: bool
    article: PackageArticleRead | None = None


class ServicePackageRead(CamelModel):
    id: uuid.UUID
    name: str
    # Ruling 176: a name per language given; the screen shows the user's, else `name`.
    name_translations: dict[str, str]
    is_active: bool
    positions: list[PackagePositionRead]
    # KAN-1389: what its work needs, copied onto a job with its positions.
    needs: NeedsRead
    version: int
    updated_at: dt.datetime


class QuickChoiceRead(CamelModel):
    """The Betrieb's «Schnellwahl» (KAN-1667): the packages a workshop order offers as buttons, in
    this order. `version` is the list's own (If-Match of its PUT), 1 before its first write."""

    package_ids: list[uuid.UUID]
    version: int
    # How many packages the list may hold: the screens show it and count against it.
    maximum: int


class QuickChoiceWrite(CamelModel):
    """The whole list, in its order (PUT with If-Match on the list's version)."""

    package_ids: list[uuid.UUID]


class ServicePackageList(CamelModel):
    items: list[ServicePackageRead]
    quick_choice: QuickChoiceRead


class PackageArticleChoice(CamelModel):
    """The catalogue screen's article search (KAN-964 PR-6): what a package keeps of an article —
    number, name, its unit and whether the unit takes decimals. No price."""

    article_id: uuid.UUID
    number: str
    name: str
    unit_name: str
    unit_takes_decimals: bool


class JobPackageCopy(CamelModel):
    """D13: put a package from the catalogue onto the job."""

    service_package_id: uuid.UUID
    # KAN-811, check 6: confirmed while somebody is clocked on an accepted job.
    confirm_while_clocked: bool = False


class PackageJobCreate(CamelModel):
    """KAN-1667: put a package onto the order as a job of its own."""

    service_package_id: uuid.UUID
