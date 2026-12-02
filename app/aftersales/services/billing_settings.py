"""The workshop order's billing setting (KAN-816; Aftersales «Core data model and
settings», O17; ruling 179) and its reader.

- **O17** `aftersales.billing_step_minutes`: the step in minutes to which the
  proposed time to bill of a labour position by time is rounded up. «Not set»
  is quiet: the proposal is exact (check 43: with a step of 15 minutes, 37
  clocked minutes are proposed as 45; without a step, as 37). It may differ per
  location (ruling 175: the order's location).

Declared here, where it is read, and registered by the composition root
`app/setting_registry.py` through `aftersales.public.register_settings`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.platform.public import SettingDeclaration, SettingKind, WhenNotSet, read_setting, register_setting

BILLING_STEP_KEY = "aftersales.billing_step_minutes"

BILLING_STEP = SettingDeclaration(
    key=BILLING_STEP_KEY,
    module="aftersales",
    kind=SettingKind.NUMBER,
    when_not_set=WhenNotSet.QUIET,
    minimum=Decimal(1),
    maximum=Decimal(60),
    unit="minutes",
)

BILLING_SETTINGS = (BILLING_STEP,)


def register_settings() -> None:
    for declaration in BILLING_SETTINGS:
        register_setting(declaration)


def billing_step_minutes(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> int | None:
    """O17 at the order's location (its own value, else the Betrieb's), or None: not set."""

    read = read_setting(db, dealership_id=dealership_id, location_id=location_id, key="aftersales.billing_step_minutes")
    if not read.is_set or not isinstance(read.value, Decimal):
        return None
    return int(read.value)
