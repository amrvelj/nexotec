"""The service catalogue in Dealer Administration (KAN-818, S1; build slice 1,
section 3.10).

Every route sits behind the router-level `aftersales` gate (D-A-04: 404 for
everyone without the module, before any role check; for platform staff the
modules of the Betrieb in the path decide, ADR-472), is the Betrieb's own
(tenant match; the platform tenant 404) and depends on the matrix row
`service_packages`: the role aftersales reads (the desk picks a package onto a
job), the manager writes (the ticket's criterion 6). The session guard counts
this router as Dealer Administration, so a manager sets the catalogue up
before activation (A-RULE-0; the data is Aftersales').

The package is the aggregate: a change is a PUT of the whole package with
If-Match on its version. A package is never deleted — `isActive: false`
takes it out of the offer (check 45). Beside it stands the «Schnellwahl»
(KAN-1667), an aggregate of its own: the list read carries it, `PUT …/quick-choice`
replaces it with If-Match on its own version. KAN-1389 (slice 6, 3.1): a package carries what its
work needs (`needs`), and the kinds of work stand beside the catalogue under `…/aftersales/work-kinds`. Every POST honours an Idempotency-Key
(the route class). A route decides no rule: it calls the service.
"""

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.aftersales.models.service_package import ServicePackage, ServicePackagePosition
from app.aftersales.schemas.service_package import (
    PackageArticleChoice,
    PackageArticleRead,
    PackagePositionRead,
    PackageTimeRead,
    QuickChoiceRead,
    QuickChoiceWrite,
    ServicePackageList,
    ServicePackageRead,
    ServicePackageWrite,
)
from app.aftersales.schemas.work_needs import (
    NamedEntryRead,
    NeedsRead,
    NeedsWrite,
    WorkKindList,
    WorkKindRead,
    WorkKindWrite,
)
from app.aftersales.services import package_quick_choice, work_kinds
from app.aftersales.services import service_packages as service
from app.aftersales.services.work_needs import NeedSet, NeedsInput
from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.errors import NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import (
    ModuleCode,
    ReadModule,
    require_administration_entitlement,
    require_module_read,
    require_read,
    require_write,
)
from app.core.tenancy import require_tenant_match
from app.db import get_db
from app.parts.public import ArticleForPackage, articles_for_package, search_articles_for_package
from app.platform.public import is_platform_dealership

router = APIRouter(
    tags=["service-catalogue"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_administration_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)

_TWO_PLACES = Decimal("0.01")
_THREE_PLACES = Decimal("0.001")
_BASE = "/dealerships/{dealership_id}/aftersales/service-packages"
_READ = require_read("service_packages")
_WRITE = require_write("service_packages")


def _guard(db: Session, dealership_id: uuid.UUID, principal: Principal) -> None:
    """The Betrieb's own and a dealer Betrieb — else 404."""

    require_tenant_match(dealership_id, principal)
    if is_platform_dealership(db, dealership_id):
        raise NotFoundError("Not found.")


def _position_read(
    position: ServicePackagePosition, articles: dict[uuid.UUID, ArticleForPackage] | None = None
) -> PackagePositionRead:
    time = None
    if position.time_quantity is not None and position.time_unit is not None:
        # As stored (two decimals), also before the row is read back.
        per_hour = position.work_units_per_hour
        time = PackageTimeRead(
            quantity=position.time_quantity.quantize(_TWO_PLACES),
            unit=position.time_unit,
            work_units_per_hour=per_hour.quantize(_TWO_PLACES) if per_hour is not None else None,
        )
    return PackagePositionRead(
        id=position.id,
        sort_index=position.sort_index,
        kind=position.kind,
        text=position.text,
        labour_category_id=position.labour_category_id,
        labour_category_label=position.labour_category_label,
        time=time,
        check_needed=position.check_needed,
        article=(
            PackageArticleRead(
                article_id=position.article_id,
                number=position.article_number or "",
                name=position.article_label or "",
                # As stored (three decimals, ADR-261), also before the row is read back.
                quantity=position.quantity.quantize(_THREE_PLACES),
                **_article_now((articles or {}).get(position.article_id)),
            )
            if position.article_id is not None and position.quantity is not None
            else None
        ),
    )


def _article_now(article: ArticleForPackage | None) -> dict:
    if article is None:
        return {"unit_name": None, "unit_takes_decimals": None, "article_active": False}
    return {"unit_name": article.unit_name, "unit_takes_decimals": article.unit_takes_decimals,
            "article_active": article.is_active}


def _articles_of(db: Session, dealership_id: uuid.UUID,
                 positions: list[ServicePackagePosition]) -> dict[uuid.UUID, ArticleForPackage]:
    """The packages' articles as Parts has them now, in one read (KAN-964 PR-6)."""

    return articles_for_package(
        db, dealership_id=dealership_id,
        article_ids={position.article_id for position in positions if position.article_id is not None},
    )


def needs_read(needs: NeedSet) -> NeedsRead:
    """KAN-1389: the three needs as a package, a kind of work or a job holds them."""

    return NeedsRead(
        technician_type=(
            NamedEntryRead(id=needs.technician_type.id, name=needs.technician_type.label)
            if needs.technician_type else None
        ),
        qualifications=[NamedEntryRead(id=entry.id, name=entry.label) for entry in needs.qualifications],
        workplace_type=(
            NamedEntryRead(id=needs.workplace_type.id, name=needs.workplace_type.label)
            if needs.workplace_type else None
        ),
        no_workplace_needed=needs.no_workplace_needed,
    )


def needs_input(body: NeedsWrite) -> NeedsInput:
    return NeedsInput(
        technician_type_id=body.technician_type_id,
        qualification_ids=tuple(body.qualification_ids),
        workplace_type_id=body.workplace_type_id,
        no_workplace_needed=body.no_workplace_needed,
    )


def _read(package: ServicePackage, positions: list[ServicePackagePosition],
          articles: dict[uuid.UUID, ArticleForPackage] | None = None, *, needs: NeedSet) -> ServicePackageRead:
    return ServicePackageRead(
        id=package.id,
        name=package.name,
        name_translations=dict(package.name_translations or {}),
        is_active=package.is_active,
        needs=needs_read(needs),
        positions=[_position_read(position, articles) for position in positions],
        version=package.version,
        updated_at=package.updated_at,
    )


def _quick_choice_read(choice: package_quick_choice.QuickChoice) -> QuickChoiceRead:
    return QuickChoiceRead(
        package_ids=choice.package_ids, version=choice.version, maximum=package_quick_choice.QUICK_CHOICE_MAX
    )


def _input(body: ServicePackageWrite) -> service.PackageInput:
    return service.PackageInput(
        name=body.name,
        name_translations=body.name_translations,
        is_active=body.is_active,
        positions=[
            service.PackagePositionInput(
                id=item.id,
                kind=item.kind,
                text=item.text,
                labour_category_id=item.labour_category_id,
                time=item.time,
                time_unit=item.time_unit,
                check_needed=item.check_needed,
                article_id=item.article_id,
                quantity=item.quantity,
            )
            for item in body.positions
        ],
        needs=needs_input(body.needs) if body.needs is not None else None,
    )


@router.get(_BASE, response_model=ServicePackageList)
def list_service_packages(
    dealership_id: uuid.UUID,
    active: bool = Query(default=False, description="Only the packages offered on a job (check 45)."),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    packages = service.list_packages(db, dealership_id=dealership_id, active_only=active)
    positions = service.positions_of(db, [package.id for package in packages])
    articles = _articles_of(db, dealership_id, [row for rows in positions.values() for row in rows])
    needs = service.needs_of_packages(db, packages)
    return ServicePackageList(
        items=[_read(package, positions[package.id], articles, needs=needs[package.id]) for package in packages],
        quick_choice=_quick_choice_read(package_quick_choice.read_quick_choice(db, dealership_id=dealership_id)),
    )


@router.post(_BASE, response_model=ServicePackageRead, status_code=201)
def create_service_package(
    dealership_id: uuid.UUID,
    body: ServicePackageWrite,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    package, positions = service.create_package(
        db, dealership_id=dealership_id, actor_id=principal.user_id, data=_input(body)
    )
    return _read(package, positions, _articles_of(db, dealership_id, positions),
                 needs=service.needs_of_packages(db, [package])[package.id])


@router.get(_BASE + "/articles", response_model=list[PackageArticleChoice])
def search_package_articles(
    dealership_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=200, description="Every word is found in the article."),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """KAN-964 PR-6 (slice 2, 3.10): the article search of the catalogue screen — the Betrieb's
    active articles every word of `q` is found in (decision 141), without a price. Who writes the
    catalogue searches; nothing here is a purchase price."""

    _guard(db, dealership_id, principal)
    return [
        PackageArticleChoice(
            article_id=found.article_id,
            number=found.number,
            name=found.name,
            unit_name=found.unit_name,
            unit_takes_decimals=found.unit_takes_decimals,
        )
        for found in search_articles_for_package(db, dealership_id=dealership_id, q=q)
    ]


@router.put(_BASE + "/quick-choice", response_model=QuickChoiceRead)
def replace_quick_choice(
    dealership_id: uuid.UUID,
    body: QuickChoiceWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """KAN-1667: the «Schnellwahl» as a whole — which packages a workshop order offers as buttons,
    and in which order. If-Match on the list's own version; no package's version moves."""

    _guard(db, dealership_id, principal)
    return _quick_choice_read(
        package_quick_choice.replace_quick_choice(
            db, dealership_id=dealership_id, package_ids=body.package_ids, expected_version=if_match,
            actor_id=principal.user_id,
        )
    )


@router.get(_BASE + "/{package_id}", response_model=ServicePackageRead)
def get_service_package(
    dealership_id: uuid.UUID,
    package_id: uuid.UUID,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    package = service.get_package_or_404(db, dealership_id=dealership_id, package_id=package_id)
    positions = service.positions_of(db, [package.id])[package.id]
    return _read(package, positions, _articles_of(db, dealership_id, positions),
                 needs=service.needs_of_packages(db, [package])[package.id])


@router.put(_BASE + "/{package_id}", response_model=ServicePackageRead)
def change_service_package(
    dealership_id: uuid.UUID,
    package_id: uuid.UUID,
    body: ServicePackageWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    package, positions = service.change_package(
        db,
        dealership_id=dealership_id,
        package_id=package_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        data=_input(body),
    )
    return _read(package, positions, _articles_of(db, dealership_id, positions),
                 needs=service.needs_of_packages(db, [package])[package.id])


# --- the kinds of work (KAN-1389, AS6-01; slice 6, 3.1, ruling 31) ------------------------------
#
# Verwaltung → Werkstatt beside the catalogue (A-RULE-0), on the same matrix row and gates: the
# role aftersales reads (the desk picks a kind on a job), the manager writes. The kind is the
# aggregate: PUT of the whole kind and DELETE, both with If-Match on its version.

_KINDS = "/dealerships/{dealership_id}/aftersales/work-kinds"


def _kind_read(kind, needs: NeedSet) -> WorkKindRead:
    return WorkKindRead(
        id=kind.id, name=kind.name, name_translations=dict(kind.name_translations or {}),
        needs=needs_read(needs), version=kind.version, updated_at=kind.updated_at,
    )


@router.get(_KINDS, response_model=WorkKindList)
def list_work_kinds(
    dealership_id: uuid.UUID,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    kinds = work_kinds.list_work_kinds(db, dealership_id=dealership_id)
    needs = work_kinds.needs_of_kinds(db, kinds)
    return WorkKindList(items=[_kind_read(kind, needs[kind.id]) for kind in kinds])


@router.post(_KINDS, response_model=WorkKindRead, status_code=201)
def create_work_kind(
    dealership_id: uuid.UUID,
    body: WorkKindWrite,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    kind = work_kinds.create_work_kind(
        db, dealership_id=dealership_id, actor_id=principal.user_id, name=body.name,
        name_translations=body.name_translations, needs=needs_input(body.needs),
    )
    return _kind_read(kind, work_kinds.needs_of(db, kind))


@router.get(_KINDS + "/{work_kind_id}", response_model=WorkKindRead)
def get_work_kind(
    dealership_id: uuid.UUID,
    work_kind_id: uuid.UUID,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    kind = work_kinds.get_work_kind_or_404(db, dealership_id=dealership_id, work_kind_id=work_kind_id)
    return _kind_read(kind, work_kinds.needs_of(db, kind))


@router.put(_KINDS + "/{work_kind_id}", response_model=WorkKindRead)
def change_work_kind(
    dealership_id: uuid.UUID,
    work_kind_id: uuid.UUID,
    body: WorkKindWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    _guard(db, dealership_id, principal)
    kind = work_kinds.change_work_kind(
        db, dealership_id=dealership_id, work_kind_id=work_kind_id, expected_version=if_match,
        actor_id=principal.user_id, name=body.name, name_translations=body.name_translations,
        needs=needs_input(body.needs),
    )
    return _kind_read(kind, work_kinds.needs_of(db, kind))


@router.delete(_KINDS + "/{work_kind_id}", status_code=204)
def delete_work_kind(
    dealership_id: uuid.UUID,
    work_kind_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """A kind no longer wanted; a job keeps the copy it took and the name it was picked under."""

    _guard(db, dealership_id, principal)
    work_kinds.delete_work_kind(
        db, dealership_id=dealership_id, work_kind_id=work_kind_id, expected_version=if_match,
        actor_id=principal.user_id,
    )
    return Response(status_code=204)
