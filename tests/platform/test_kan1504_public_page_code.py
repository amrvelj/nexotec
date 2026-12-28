"""KAN-1504 (ADR-519; slice 10, O-1, O-2): every location holds the random code of its public page,
and `platform.public.resolve_public_page` turns a code into its Betrieb and location — or None, the
same for every refusal (check 1102's reasons, judged here at the source; the route's answer is
`tests/aftersales/test_kan1504_public_booking_surface.py`).

Migration 286477e50527 gives every existing location its code, run for real on a throwaway database."""

import datetime as dt
import os
import uuid

import pytest
from sqlalchemy import create_engine, insert, select, text, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import (
    PUBLIC_PAGE_CODE_LENGTH,
    DealerGroup,
    Dealership,
    DealershipStatus,
    FranchiseType,
    Location,
    new_public_page_code,
)
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.public import PublicPage, resolve_public_page
from tests.dealership_support import valid_uid
from tests.identity_support import create_dealership
from tests.migration_support import run_alembic, scratch_database
from tests.platform.test_dealership import _bearer, _token

_BEFORE = "e3a8c5d2f714"  # the platform head before this migration
_THIS = "286477e50527"
_SHAPE = f"^[A-Za-z0-9_-]{{{PUBLIC_PAGE_CODE_LENGTH}}}$"


def _first_location(db: Session, dealership_id: str) -> Location:
    return db.scalars(select(Location).where(Location.tenant_id == uuid.UUID(dealership_id))).one()


def _grant_aftersales(db: Session, dealership_id: str) -> None:
    db.add(ModuleEntitlement(dealership_id=uuid.UUID(dealership_id), module=ModuleCode.AFTERSALES))
    db.commit()


def test_a_new_code_is_22_characters_of_the_url_safe_alphabet_and_never_the_same():
    import re

    codes = {new_public_page_code() for _ in range(2000)}
    assert len(codes) == 2000
    assert all(re.fullmatch(_SHAPE[1:-1], code) for code in codes)


def test_every_new_location_gets_its_own_code(client, db_session):
    """The Betrieb's first location (created with the Betrieb) and one added on the Locations screen."""

    zurich = create_dealership(client)
    response = client.post(
        f"/v1/dealerships/{zurich}/locations",
        json={
            "code": "ZH-WIN",
            "name": "Winterthur",
            "addressStreet": "Technikumstrasse",
            "addressHouseNumber": "9",
            "addressPostalCode": "8400",
            "addressLocality": "Winterthur",
            "addressCanton": "ZH",
        },
        headers=_bearer(_token(tenant_id=uuid.UUID(zurich), is_dealer_manager=True)),
    )
    assert response.status_code == 201, response.text
    assert "publicPageCode" not in response.json()  # showing it to the manager is AS10-03's

    codes = db_session.scalars(select(Location.public_page_code).where(Location.tenant_id == uuid.UUID(zurich))).all()
    assert len(codes) == len(set(codes)) == 2
    assert all(len(code) == PUBLIC_PAGE_CODE_LENGTH for code in codes)


def test_the_code_resolves_to_its_betrieb_and_location_and_every_refusal_is_none(client, db_session):
    zurich = create_dealership(client)
    _grant_aftersales(db_session, zurich)
    location = _first_location(db_session, zurich)
    now = utcnow()

    assert resolve_public_page(db_session, location.public_page_code, now=now) == PublicPage(
        dealership_id=uuid.UUID(zurich), location_id=location.id
    )
    # A malformed code is judged before any query; an unknown one finds nothing.
    for code in (
        "",
        "short",
        location.public_page_code + "x",
        location.public_page_code[:-1] + "!",
        location.public_page_code[:-1] + "é",
        new_public_page_code(),
    ):
        assert resolve_public_page(db_session, code, now=now) is None, code

    # The module is judged at `now`: before its grant, and after it ended.
    assert resolve_public_page(db_session, location.public_page_code, now=now - dt.timedelta(days=1)) is None
    db_session.execute(update(ModuleEntitlement).values(valid_to=now + dt.timedelta(hours=1)))
    db_session.commit()
    assert resolve_public_page(db_session, location.public_page_code, now=now + dt.timedelta(hours=2)) is None
    assert resolve_public_page(db_session, location.public_page_code, now=now) is not None

    for status in (DealershipStatus.PENDING_ONBOARDING, DealershipStatus.SUSPENDED, DealershipStatus.OFFBOARDED):
        db_session.execute(update(Dealership).where(Dealership.id == uuid.UUID(zurich)).values(status=status))
        db_session.commit()
        assert resolve_public_page(db_session, location.public_page_code, now=now) is None, status
    db_session.execute(
        update(Dealership).where(Dealership.id == uuid.UUID(zurich)).values(status=DealershipStatus.ACTIVE)
    )
    db_session.execute(update(Location).where(Location.id == location.id).values(is_active=False))
    db_session.commit()
    assert resolve_public_page(db_session, location.public_page_code, now=now) is None


def test_a_betrieb_without_aftersales_resolves_nothing(client, db_session):
    sales_only = create_dealership(client)
    db_session.add(ModuleEntitlement(dealership_id=uuid.UUID(sales_only), module=ModuleCode.SALES))
    db_session.commit()

    assert (
        resolve_public_page(db_session, _first_location(db_session, sales_only).public_page_code, now=utcnow()) is None
    )


_LOCATION = text(
    "INSERT INTO location (id, tenant_id, name, location_types, is_active, version, created_at, updated_at) "
    "VALUES (:id, :tenant, :name, '[]', :active, 1, now(), now())"
)


@pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")
def test_the_migration_gives_every_existing_location_its_own_code_and_downgrades():
    with scratch_database() as url:
        run_alembic(url, "upgrade", _BEFORE).expect_ok()
        engine = create_engine(url)
        try:
            with Session(engine) as session:
                group = DealerGroup(name="Gruppe")
                session.add(group)
                session.flush()
                dealership_id = session.execute(
                    insert(Dealership.__table__)
                    .values(
                        dealer_group_id=group.id,
                        legal_name="Garage Alt AG",
                        franchise_type=FranchiseType.INDEPENDENT,
                        address_street="Bahnhofstrasse",
                        address_house_number="1",
                        address_postal_code="8001",
                        address_locality="Zürich",
                        address_canton="ZH",
                        phone="+41441234567",
                        uid=valid_uid(),
                    )
                    .returning(Dealership.__table__.c.id)
                ).scalar_one()
                ids = [uuid.uuid4() for _ in range(5)]
                for index, location_id in enumerate(ids):
                    session.execute(
                        _LOCATION,
                        {"id": location_id, "tenant": dealership_id, "name": f"Site {index}", "active": index != 4},
                    )
                session.commit()
        finally:
            engine.dispose()

        run_alembic(url, "upgrade", _THIS).expect_ok()
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                codes = dict(conn.execute(text("SELECT id, public_page_code FROM location")).all())
                assert set(codes) == set(ids)  # an inactive site too: its page answers «not found», not its code
                assert len(set(codes.values())) == len(ids)
                assert all(
                    conn.execute(text("SELECT :c ~ :shape"), {"c": code, "shape": _SHAPE}).scalar()
                    for code in codes.values()
                )
                nullable = conn.execute(
                    text(
                        "SELECT is_nullable FROM information_schema.columns WHERE table_name = 'location' AND column_name = 'public_page_code'"
                    )
                ).scalar_one()
                assert nullable == "NO"
        finally:
            engine.dispose()

        run_alembic(url, "downgrade", _BEFORE).expect_ok()
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                columns = (
                    conn.execute(
                        text("SELECT column_name FROM information_schema.columns WHERE table_name = 'location'")
                    )
                    .scalars()
                    .all()
                )
                assert "public_page_code" not in columns
        finally:
            engine.dispose()
