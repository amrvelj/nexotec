"""KAN-862 (Anto, 2026-12-02, «record only»): the fence around a user who writes `record`
configurations only — the role `aftersales`, which the workshop desk identifies a car without
its VIN with.

That role never writes a configuration another host holds: a stock item's, an offer's or a
contract's (its car or its trade-in), a valuation's. Its «Konfiguration bearbeiten» exists on
no such screen, and the configuration PATCH does not check its host
(`vehicle-configurator-hosts.md`), so the server refuses it here (403
`configuration_held_by_another_host`).

Vehicle sits below those hosts and names none (ADR-131): the composition root
`app/configuration_host_registry.py` hands their read-only `referenced_configuration_ids` in at
start-up — the same readers the daily purge of untaken configurations asks. The workshop's own
host (the service order) is not among them: the desk writes the configuration its order holds.
Unregistered, the fence refuses to answer rather than let a write through.

KAN-916 (ADR-242 (1), (4)): the workshop's own host fences something else — the car's identity. A
configuration a workshop order or stay names is a car known by its plate: the configurator's PATCH
never empties that plate (the order was created only with one, and the desk and the phone find the
car by it) and never writes its VIN, which arrives through the workshop's one service function «the
VIN arrives» and is corrected through its «VIN korrigieren» (KAN-935). The composition root hands in
the workshop's reader as `register_hosts_keeping_car_identity`; whoever writes, the PATCH refuses.

KAN-955 (Anto, 2026-12-15): a stock car needs at least brand and model, and its name is its
configuration's (ADR-117 (2)). The composition root hands in Stock's reader as
`register_hosts_naming_stock_cars`: the PATCH empties neither on a configuration a stock car holds.

KAN-1558 (Anto's ruling 5 on KAN-1263; ADR-NEW-1558): a car the Betrieb holds is never named by a second
car in stock. Which cars are in stock is the host's to judge, so the composition root hands in a judgement,
not a reader (`register_hosts_judging_a_typed_vin`): the PATCH asks it before it writes a changed VIN, in its own
transaction, and the host's refusal (409 `vin_already_in_stock`, naming the holder) is the answer. The
host writes nothing.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Sequence
from typing import Protocol

from sqlalchemy.orm import Session

HeldByHost = Callable[[Session, Iterable[uuid.UUID]], set[uuid.UUID]]


class JudgesTypedVin(Protocol):
    """Raises the host's refusal, or returns nothing. Reads only; it may lock until the caller commits."""

    def __call__(self, db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str) -> None: ...


_hosts: tuple[HeldByHost, ...] | None = None
_identity_keepers: tuple[HeldByHost, ...] | None = None
_stock_car_hosts: tuple[HeldByHost, ...] | None = None
_vin_judges: tuple[JudgesTypedVin, ...] | None = None


def register_hosts_fencing_record_writers(hosts: Sequence[HeldByHost]) -> None:
    """The composition root's door. Registering again replaces the set (harmless)."""

    global _hosts
    _hosts = tuple(hosts)


def held_by_another_host(db: Session, configuration_id: uuid.UUID) -> bool:
    """Whether a host outside the workshop holds the configuration. A SELECT per host."""

    if _hosts is None:
        raise RuntimeError("record_writer_fence: no configuration hosts registered (app.main not loaded)")
    return any(configuration_id in held(db, [configuration_id]) for held in _hosts)


def register_hosts_keeping_car_identity(hosts: Sequence[HeldByHost]) -> None:
    """The composition root's door for KAN-916. Registering again replaces the set (harmless)."""

    global _identity_keepers
    _identity_keepers = tuple(hosts)


def car_identity_kept_by_host(db: Session, configuration_id: uuid.UUID) -> bool:
    """Whether a host (the workshop) keeps the configuration's VIN and plate. A SELECT per host."""

    if _identity_keepers is None:
        raise RuntimeError("record_writer_fence: no identity-keeping hosts registered (app.main not loaded)")
    return any(configuration_id in held(db, [configuration_id]) for held in _identity_keepers)


def register_hosts_naming_stock_cars(hosts: Sequence[HeldByHost]) -> None:
    """The composition root's door for KAN-955. Registering again replaces the set (harmless)."""

    global _stock_car_hosts
    _stock_car_hosts = tuple(hosts)


def names_a_stock_car(db: Session, configuration_id: uuid.UUID) -> bool:
    """Whether a stock car is named by the configuration. A SELECT per host."""

    if _stock_car_hosts is None:
        raise RuntimeError("record_writer_fence: no stock-car hosts registered (app.main not loaded)")
    return any(configuration_id in held(db, [configuration_id]) for held in _stock_car_hosts)


def register_hosts_judging_a_typed_vin(hosts: Sequence[JudgesTypedVin]) -> None:
    """The composition root's door for KAN-1558. Registering again replaces the set (harmless)."""

    global _vin_judges
    _vin_judges = tuple(hosts)


def ask_hosts_about_a_typed_vin(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str) -> None:
    """Every registered host judges the VIN about to be written on the configuration; the first refusal is raised."""

    if _vin_judges is None:
        raise RuntimeError("record_writer_fence: no hosts judging a typed VIN registered (app.main not loaded)")
    for judge in _vin_judges:
        judge(db, tenant_id=tenant_id, configuration_id=configuration_id, vin=vin)
