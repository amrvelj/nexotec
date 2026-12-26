"""The registration («Einlösung») of a sold car: which points are on its list, and whether one is
still open (KAN-1378, HO-04; slice H-6, H-7, H-9; ADR-408 (1)). What the screen reads is
`contract_registration_view.py`, the writes `contract_registration_edit.py`.

- **The list** depends on who registers (`listed_codes`): the garage's fixed points, the buyer's
  two, or none. «MFK» is on the garage's list once somebody added it by hand (its row exists); the
  contract term «ab MFK» is HO-03's. «Code 178» is on it for a leasing contract only. A point off
  the list keeps its row: changing the choice hides ticks, it never deletes them.
- **Open** (`is_registration_open`) is the mark of the view «Übergaben»: a point on the list neither
  done nor «entfällt», the buyer's optional «Kontrollschilder» aside. It holds nothing (H-9).
  The deal row keeps a copy; reconciliation works the same out in SQL.
"""

from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.sales.models.contract import SIGNED_STATUSES, FinancingKind, SalesContract
from app.sales.models.contract_registration import (
    RegistrationMode,
    RegistrationPointCode,
    RegistrationPointState,
    SalesContractRegistration,
    SalesContractRegistrationPoint,
)

# What counts as open: on every garage registration, and on a buyer's.
GARAGE_CODES = (
    RegistrationPointCode.INSURANCE,
    RegistrationPointCode.PAPERS_IN,
    RegistrationPointCode.PLATES,
    RegistrationPointCode.NEW_REGISTRATION_DOC,
)
BUYER_CODES = (RegistrationPointCode.BUYER_PAPERS_GIVEN,)

Points = Mapping[RegistrationPointCode, SalesContractRegistrationPoint]


def registration_of(
    db: Session, contract: SalesContract, *, for_update: bool = False
) -> SalesContractRegistration | None:
    stmt = select(SalesContractRegistration).where(
        SalesContractRegistration.tenant_id == contract.tenant_id,
        SalesContractRegistration.contract_id == contract.id,
    )
    return db.scalar(stmt.with_for_update() if for_update else stmt)


def points_of(db: Session, contract: SalesContract) -> dict[RegistrationPointCode, SalesContractRegistrationPoint]:
    """Every saved point of the contract, hidden ones too."""

    rows = db.scalars(
        select(SalesContractRegistrationPoint).where(
            SalesContractRegistrationPoint.tenant_id == contract.tenant_id,
            SalesContractRegistrationPoint.contract_id == contract.id,
        )
    )
    return {row.code: row for row in rows}


def mode_of(registration: SalesContractRegistration | None) -> RegistrationMode:
    return registration.mode if registration is not None else RegistrationMode.GARAGE


def listed_codes(contract: SalesContract, *, mode: RegistrationMode, points: Points) -> list[RegistrationPointCode]:
    """The points on the contract's list, in the order a registration goes through them."""

    if mode is RegistrationMode.NONE:
        return []
    if mode is RegistrationMode.BUYER:
        return [*BUYER_CODES, RegistrationPointCode.PLATES]
    codes = [RegistrationPointCode.INSURANCE, RegistrationPointCode.PAPERS_IN, RegistrationPointCode.PLATES]
    if RegistrationPointCode.MFK in points:
        codes.append(RegistrationPointCode.MFK)
    if contract.financing is FinancingKind.LEASING:
        codes.append(RegistrationPointCode.CODE_178)
    return [*codes, RegistrationPointCode.NEW_REGISTRATION_DOC]


def is_optional(code: RegistrationPointCode, mode: RegistrationMode) -> bool:
    return mode is RegistrationMode.BUYER and code is RegistrationPointCode.PLATES


def _open(points: Points, code: RegistrationPointCode) -> bool:
    row = points.get(code)
    return row is None or row.state is RegistrationPointState.OPEN


def is_open(contract: SalesContract, mode: RegistrationMode, points: Points) -> bool:
    return contract.status in SIGNED_STATUSES and any(
        _open(points, code) for code in listed_codes(contract, mode=mode, points=points) if not is_optional(code, mode)
    )


def is_registration_open(db: Session, contract: SalesContract) -> bool:
    """The deal row's mark: only a signed contract has a registration."""

    if contract.status not in SIGNED_STATUSES:
        return False
    return is_open(contract, mode_of(registration_of(db, contract)), points_of(db, contract))
