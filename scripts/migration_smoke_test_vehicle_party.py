"""The migration smoke test's vehicle party row (KAN-697, CI only), split from
`scripts/seed_migration_smoke_test.py` like `migration_smoke_test_catalogue.py`
(KAN-688: the source-file ratchet scans `scripts/` too).

KAN-79 retired the legacy `vehicle` table and with it the seed's party row:
the round trip's downgrade recreates `vehicle` empty and re-adds PR-2's
foreign key `vehicle_party.vehicle_id` onto it, which any party row would
break. The upgrade-from-main job never downgrades, so there one row comes
back — written only when the seed is called with `--upgrade-from-main`, never
before the round trip's downgrade — and `verify_migration_smoke_test_seed.py`
checks it survived this branch's migrations. `vehicle_party` is live and gains
columns often (KAN-84, KAN-177, KAN-644, KAN-672); this is what catches a
migration that breaks existing party rows.

The row is written with only the columns main's table has
(`migration_smoke_test_live_insert.py`), so a branch adding a column still
seeds. It writes the contact context's table only and never commits — the
seed's one commit does.
"""

import datetime as dt
import uuid

from migration_smoke_test_catalogue import SMOKE_TEST_VEHICLE_NUMBER, SMOKE_TEST_VEHICLE_VIN
from migration_smoke_test_live_insert import insert_live_columns
from sqlalchemy.orm import Session

from app.contact.models.vehicle_party import VehicleParty, VehiclePartyRole
from app.core.uuid7 import uuid7

# Fixed, known values the companion verify script looks the row up by.
SMOKE_TEST_PARTY_ROLE = VehiclePartyRole.OWNER
SMOKE_TEST_PARTY_EFFECTIVE_FROM = dt.datetime(2020, 3, 1, 8, 0, tzinfo=dt.UTC)


def seed_vehicle_party(db: Session, *, contact_id: uuid.UUID, vehicle_id: uuid.UUID) -> None:
    """One current owner row: the seeded contact holds the seeded vehicle-mdm
    record, with the vehicle's label copied as the three-column pattern has it."""

    insert_live_columns(
        db,
        VehicleParty,
        {
            "id": uuid7(),
            "vehicle_id": vehicle_id,
            "contact_id": contact_id,
            "role": SMOKE_TEST_PARTY_ROLE,
            "effective_from": SMOKE_TEST_PARTY_EFFECTIVE_FROM,
            "effective_to": None,
            "vehicle_vin": SMOKE_TEST_VEHICLE_VIN,
            "vehicle_number": SMOKE_TEST_VEHICLE_NUMBER,
            "vehicle_label_refreshed_at": SMOKE_TEST_PARTY_EFFECTIVE_FROM,
        },
    )
    db.flush()
