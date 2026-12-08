"""KAN-461 PR-2, exit criterion 4 for Contacts: `GET /v1/contacts` timed as
the Stock grid is (`list_query_measure.py` says how), on a dealer group of
`--items` contacts (default 50'000 — ten times a large group's 5'000) with
their phones, e-mail addresses, domicile addresses, tags, roles and contact
groups, beside `--other-tenants` other groups of the same size. The
worked-out columns (the ADR-067 projections, name, «Kontakt», tags, roles,
contact groups) are subqueries over those child rows.

    python scripts/measure_contact_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import datetime as dt
import random
import sys
import uuid
from decimal import Decimal

from list_query_measure import Grid, main


def _seed_contacts(session_factory, group_id: uuid.UUID, count: int, rng: random.Random) -> None:
    """`count` contacts of one dealer group with their child rows, inserted
    table by table (executemany): ~70% a mobile number, ~40% a landline,
    ~80% an e-mail address, ~75% a domicile address, 0–2 tags, a role,
    ~50% a contact group; a closed or do-not-use row here and there."""

    from sqlalchemy import insert

    from app.contact.models.contact import (
        AddressType,
        Contact,
        ContactAddress,
        ContactEmail,
        ContactGroupAssignment,
        ContactLifecycleStatus,
        ContactPhone,
        ContactRole,
        ContactRoleAssignment,
        ContactTag,
        ContactType,
        EmailType,
        Language,
        PhoneType,
    )
    from app.core.base import utcnow
    from app.core.uuid7 import uuid7

    now = utcnow()
    first = ["Anna", "Beat", "Carla", "Daniel", "Elena", "Fabio", "Gina", "Hans", "Ines", "Jonas", "Lea", "Marco"]
    last = ["Müller", "Meier", "Schmid", "Keller", "Weber", "Huber", "Schneider", "Meyer", "Steiner", "Fischer",
            "Gerber", "Brunner", "Baumann", "Frei", "Zimmermann", "Moser", "Widmer", "Wyss", "Graf", "Roth"]
    towns = [("8001", "Zürich", "ZH"), ("3011", "Bern", "BE"), ("4051", "Basel", "BS"), ("1003", "Lausanne", "VD"),
             ("6003", "Luzern", "LU"), ("9000", "St. Gallen", "SG"), ("6900", "Lugano", "TI"), ("1201", "Genève", "GE")]
    tags = ["VIP", "Flotte", "Leasing", "Stammkunde", "Werkstatt", "Neuwagen", "Occasion", "Newsletter"]

    def maybe(value, empty=0.3):
        return None if rng.random() < empty else value

    def row(**values):
        return {"id": uuid7(), "group_id": group_id, "created_at": now, "updated_at": now, **values}

    tables: dict[type, list[dict]] = {model: [] for model in (
        Contact, ContactPhone, ContactEmail, ContactAddress, ContactTag, ContactRoleAssignment, ContactGroupAssignment)}

    def flush(db) -> None:
        for model, rows in tables.items():
            if rows:
                db.execute(insert(model), rows)
                rows.clear()
        db.commit()

    with session_factory() as db:
        for i in range(count):
            business = rng.random() < 0.2
            contact_id = uuid7()
            tables[Contact].append(row(
                id=contact_id, contact_number=f"K-{i:06d}", version=1,
                contact_type=ContactType.BUSINESS if business else ContactType.INDIVIDUAL,
                language=rng.choice(list(Language)),
                first_name=None if business else rng.choice(first),
                last_name=None if business else rng.choice(last),
                company_name=f"{rng.choice(last)} {rng.choice(['AG', 'GmbH', 'Garage'])}" if business else None,
                lifecycle_status=rng.choice([s for s in ContactLifecycleStatus if s is not ContactLifecycleStatus.MERGED]),
                gender="unspecified", marketing_consent=rng.random() < 0.4, newsletter=rng.random() < 0.3,
                credit_block=rng.random() < 0.02, blocked=rng.random() < 0.01, vat_registered=business,
                vat_status_confirmed=False, advisor_label=maybe(f"{rng.choice(first)} {rng.choice(last)}", 0.2),
                birth_date=maybe((now - dt.timedelta(days=rng.randint(6_500, 30_000))).date(), 0.6),
                credit_limit=maybe(Decimal(rng.randint(0, 50_000)), 0.8), notes=maybe(f"Notiz {i}", 0.8),
                next_follow_up=maybe((now + dt.timedelta(days=rng.randint(-200, 200))).date(), 0.8),
                created_at=now - dt.timedelta(days=rng.randint(0, 3000)),
                updated_at=now - dt.timedelta(minutes=rng.randint(0, 2_000_000)),
            ))
            for phone_type, share in ((PhoneType.MOBILE, 0.7), (PhoneType.LANDLINE, 0.4), (PhoneType.WORK, 0.15)):
                if rng.random() < share:
                    number = f"+417{rng.randint(0, 10**8):08d}"
                    tables[ContactPhone].append(row(
                        contact_id=contact_id, phone_type=phone_type, phone_e164=number, phone_normalised=number,
                        is_primary=True, valid_from=now, valid_to=now if rng.random() < 0.03 else None,
                        do_not_use=rng.random() < 0.02, consent_granted=False,
                    ))
            if rng.random() < 0.8:
                email_type = EmailType.WORK if business else EmailType.PERSONAL
                tables[ContactEmail].append(row(
                    contact_id=contact_id, email_type=email_type, email_address=f"kontakt{i}@example.ch",
                    is_primary=True, valid_from=now, do_not_use=False, consent_granted=False,
                ))
            if rng.random() < 0.75:
                postal, town, canton = rng.choice(towns)
                tables[ContactAddress].append(row(
                    contact_id=contact_id, address_type=AddressType.DOMICILE, address_street="Bahnhofstrasse",
                    address_house_number=str(rng.randint(1, 200)), address_postal_code=postal,
                    address_locality=town, address_canton=canton, address_country="CH", is_primary=True,
                    valid_from=now, do_not_use=False, consent_granted=False,
                ))
            for tag in rng.sample(tags, rng.choice([0, 0, 1, 2])):
                tables[ContactTag].append(row(contact_id=contact_id, tag=tag))
            tables[ContactRoleAssignment].append(row(
                contact_id=contact_id, role=ContactRole.SUPPLIER if business and rng.random() < 0.3 else ContactRole.CUSTOMER,
                valid_from=now,
            ))
            if rng.random() < 0.5:
                tables[ContactGroupAssignment].append(row(
                    contact_id=contact_id, value_code=rng.choice(["privat", "gewerbe", "flotte"]),
                ))
            if len(tables[Contact]) >= 2000:
                flush(db)
        flush(db)


def _registry():
    # Imported here, after the harness has pointed `DMS_DATABASE_URL` at the seeded database:
    # a module-level import would build `app.db`'s engine for the default one.
    from app.contact.services.contact_grid import CONTACT_COLUMNS

    return CONTACT_COLUMNS


CONTACT_GRID = Grid(
    path="/v1/contacts", registry=_registry, seed=_seed_contacts, items=50_000, other_tenants=3,
    tables=("contact", "contact_phone", "contact_email", "contact_address", "contact_tag", "contact_role",
            "contact_group_assignment"),
    role="sales", scoped_by_group=True,
)


if __name__ == "__main__":
    sys.exit(main(CONTACT_GRID, __doc__ or ""))
