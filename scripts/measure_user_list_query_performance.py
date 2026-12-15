"""KAN-461 PR-4b, exit criterion 4 for Users: `GET /v1/dealerships/{id}/users`
timed as the Stock grid is (`list_query_measure.py` says how), on a business of
`--items` people (default 1'000), beside `--other-tenants` other businesses of
the same size. The size is an assumption, stated so it can be corrected: the
largest Betrieb we expect has about 100 people on its Users screen - staff,
leavers kept for their history (a user is deactivated, never deleted, A-RULE-5)
and invitations - times ten. Every optional column is empty on a share of the
rows, as a real list is.

    python scripts/measure_user_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import datetime as dt
import random
import sys
import uuid

from list_query_measure import Grid, main

_FIRST = ["Anna", "Beat", "Carla", "Dario", "Élodie", "Fabienne", "Gianluca", "Hans", "Irène", "Jürg", "Laura", "Marco"]
_LAST = ["Keller", "Frei", "Gross", "Müller", "Bianchi", "Roux", "Zanetti", "Ägerter", "Meier", "Schmid", "Weber", "Rossi"]
_DEPARTMENTS = ["Verkauf", "Werkstatt", "Service", "Teile", "Administration", None, None]


def _seed_users(session_factory, tenant_id: uuid.UUID, count: int, rng: random.Random) -> None:
    """`count` people of one business: ~70% active, ~10% invited, ~5% suspended, ~15%
    deactivated (with a date and a reason); about one in ten a manager; the optional
    columns empty on a share of the rows."""

    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.platform.identity.models.user import EmploymentStatus, User, UserRole, UserStatus

    now = utcnow()
    rows: list[dict] = []
    with session_factory() as db:
        for _ in range(count):
            created = now - dt.timedelta(minutes=rng.randint(0, 8 * 365 * 24 * 60))
            status = rng.choices(
                [UserStatus.ACTIVE, UserStatus.INVITED, UserStatus.SUSPENDED, UserStatus.DEACTIVATED], [70, 10, 5, 15]
            )[0]
            deactivated = status is UserStatus.DEACTIVATED
            user_id = uuid7()
            rows.append({
                "id": user_id, "tenant_id": tenant_id, "version": 1, "created_at": created,
                "updated_at": created + dt.timedelta(days=rng.randint(0, 300)), "created_by": None, "updated_by": None,
                "first_name": rng.choice(_FIRST), "last_name": rng.choice(_LAST),
                "email": f"u{user_id.hex}@example.ch", "auth_identity_id": f"perf-{user_id.hex}",
                "phone": None if rng.random() < 0.4 else f"+4179{rng.randint(1_000_000, 9_999_999)}",
                "direct_dial": None if rng.random() < 0.7 else f"+4144{rng.randint(1_000_000, 9_999_999)}",
                "role": rng.choice(list(UserRole)), "access_roles": ["sales"], "is_dealer_manager": rng.random() < 0.1,
                "employment_status": EmploymentStatus.TERMINATED if deactivated else rng.choice(
                    [EmploymentStatus.ACTIVE] * 9 + [EmploymentStatus.ON_LEAVE]),
                "status": status, "department": rng.choice(_DEPARTMENTS),
                "employee_number": None if rng.random() < 0.3 else f"E-{rng.randint(1, 99_999)}",
                "line_manager_user_id": None, "sales_advisor_code": None if rng.random() < 0.8 else f"VB-{rng.randint(1, 999)}",
                "commission_relevant": rng.random() < 0.3,
                "valid_from": None if rng.random() < 0.5 else created.date(),
                "valid_to": None if rng.random() < 0.85 else (created + dt.timedelta(days=rng.randint(30, 2000))).date(),
                "invited_at": created,
                "last_login_at": None if status is UserStatus.INVITED else now - dt.timedelta(minutes=rng.randint(1, 400_000)),
                "deactivated_at": now - dt.timedelta(days=rng.randint(1, 2000)) if deactivated else None,
                "deactivation_reason": "Austritt" if deactivated else None,
                "signature_image_ref": None if rng.random() < 0.6 else f"sig/{user_id.hex}",
                "photo_ref": None, "correspondence_language": None if rng.random() < 0.7 else rng.choice(["de", "fr", "it"]),
                "signature_block": None if rng.random() < 0.7 else "Verkaufsberater\nTelefon 044 000 00 00",
            })
            if len(rows) >= 5000:
                db.execute(insert(User), rows)
                rows.clear()
        if rows:
            db.execute(insert(User), rows)
        db.commit()


def _registry():
    # Imported here, after the harness has pointed `DMS_DATABASE_URL` at the seeded database.
    from app.platform.identity.services.user_grid import USER_COLUMNS

    return USER_COLUMNS


USER_GRID = Grid(
    path="/v1/dealerships/{scope}/users", registry=_registry, seed=_seed_users, items=1_000, other_tenants=4,
    tables=('"user"',), role="sales", dealer_manager=True,  # quoted: `user` is a reserved word
)


if __name__ == "__main__":
    sys.exit(main(USER_GRID, __doc__ or ""))
