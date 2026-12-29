"""Capability checks (WP-2 PR-2, closes G-08 and the RP-1 leak).

`_WRITE_ROLES` used to conflate two different questions — "may this
principal administer the dealership?" and "may this principal write this
particular kind of record?" — into one role tuple per module. This module
answers them separately: CAPABILITY_MATRIX is a direct transcription of the
Dealer Administration PRD's permission matrix (formerly the "Roles &
Permissions" page), and
require_read()/require_write() are the dependency factories every write
endpoint that used to read `_WRITE_ROLES` now depends on instead.

Every row of the Dealer Administration PRD's permission matrix is listed
(KAN-198), whether or not an endpoint guards it yet — the rows and the
registry are held equal by tests/platform/test_permission_matrix_mirrors_prd.py from
a fixture that mirrors the Notion table; a row where the code deliberately
enforces less than the matrix grants declares that in the fixture with a
ticket (none since KAN-376 closed the stock_items one). Module entitlements
(D-A-04) are the other half of "access = entitlement × role":
require_entitlement below.

Rule 9 on that page: "A capability that appears in a module PRD but not in
this matrix is not shippable." The inverse holds here — CAPABILITY_MATRIX
is the only place this mapping is allowed to live; an endpoint reaching for
its own ad hoc role tuple again is exactly the mistake this module exists
to prevent.
"""

import dataclasses
import enum
import uuid
from collections.abc import Callable, Collection, Mapping
from types import MappingProxyType

from fastapi import Depends, Path, Request
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, Principal, get_current_principal
from app.core.errors import ForbiddenError, NotFoundError, UnauthorizedError
from app.core.private_figures import PrivateFigure, withhold_figures_of
from app.db import get_db


class ModuleCode(str, enum.Enum):
    """The module entitlements a Betrieb can hold (D-A-04, D-A-10): what
    Nexotec has licensed to it, set by platform_admin. `sales` is one of them
    since D-A-10 — a service-only garage is created without it and is a normal
    configuration, not a degraded one. The vocabulary lives here because the
    gate (`require_entitlement`) is core code; the rows live in platform's
    `module_entitlement` table."""

    SALES = "sales"
    AFTERSALES = "aftersales"
    PARTS = "parts"
    FINANCE = "finance"
    REPORTING = "reporting"


ALL_MODULES: frozenset[str] = frozenset(module.value for module in ModuleCode)


@dataclasses.dataclass(frozen=True)
class Capability:
    # None = every authenticated role within the tenant may read it
    # (the matrix's "Any role" cells). An empty frozenset is different from
    # None: it means no *functional* role grants it — only is_dealer_manager
    # does (the matrix's "manager"-only cells, e.g. dealership_users' read).
    read_roles: frozenset[AccessRole] | None
    write_roles: frozenset[AccessRole]
    # False for the matrix's "Nobody" write cells (audit logs, the derived
    # views, the platform-only rows): append-only or platform-owned, not
    # even the dealer manager. Every other capability defaults to True,
    # matching ADR-026: the manager flag grants write everywhere in its own
    # dealership.
    manager_can_write: bool = True
    # False for the matrix's platform_admin-only read cells (recovery
    # actions, dealer groups, the canonical taxonomy) and for the rows the
    # matrix reserves to "the user himself" (notification preferences):
    # the manager flag does not open them. Everywhere else the manager reads
    # whatever the dealership holds (ADR-049).
    manager_can_read: bool = True


_ANY = None
_MANAGER_ONLY: frozenset[AccessRole] = frozenset()
_S, _AS, _P, _I, _F, _AU = (
    AccessRole.SALES,
    AccessRole.AFTERSALES,
    AccessRole.PARTS,
    AccessRole.INVENTORY,
    AccessRole.FINANCE,
    AccessRole.AUDITOR,
)
_T = AccessRole.TECHNICIAN
# KAN-869 (decision 7; Anto, 2026-11-29 and 2026-11-30): the rows that carry money — stock, sales,
# valuations — are read by every functional role but the technician. A technician who also holds
# another role passes through that role; every user holds at least one (`access_roles` min 1).
# Contacts, vehicle MDM / the catalogue and configurations stay «Any role».
# The routers of these rows gate their routes with the row's `require_read`
# (tests/architecture/test_technician_reads_no_money.py).
_NOT_TECHNICIAN: frozenset[AccessRole] = frozenset({_S, _AS, _P, _I, _F, _AU})

# One entry per row of the Dealer Administration PRD's permission matrix
# (A-RULE-6: guards are generated from the matrix, a capability without a row
# is not shippable). tests/fixtures/permission_matrix.json mirrors the Notion
# table row by row and tests/platform/test_permission_matrix_mirrors_prd.py fails when
# this registry and the fixture disagree. `read_roles=None` = "Any role"; an
# empty set = manager only (plus platform_admin, who passes every check);
# `manager_can_write=False` = the matrix's "Nobody" cell.
CAPABILITY_MATRIX: dict[str, Capability] = {
    # --- shipped modules --------------------------------------------------
    # KAN-464 Q3 (Anto, 2026-11-14, A): inventory (purchasing) writes
    # contacts too and gives the supplier role; the customer role and its
    # data (lifecycle, advisor, credit block, a merge of a customer) stay
    # with sales and aftersales — the next row.
    "contacts": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS, _I})),
    "contact_customer_role": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS})),
    "vehicle_mdm": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS, _I})),
    "contact_vehicle_links": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS})),
    # "Stock and pipeline vehicles": inventory AND sales write (Anto,
    # 2026-10-17, following the matrix; WP-7 PR-1 had inventory only). The
    # key guards only the stock item's own record (create, patch, options);
    # purchase booking, Wagenbuch entries, condition, publishing and
    # reservation depend on their own rows below (KAN-376), so the widening
    # opens none of the writes the matrix keeps from sales.
    "stock_items": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_I, _S})),
    "stock_acquisition": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_I})),
    "stock_condition": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_I, _S})),
    # KAN-557 «VIN korrigieren» (ADR-116): rewrites the VIN on the stock item,
    # its vehicle-mdm record and its configuration — the dealer manager only.
    "stock_vin_correction": Capability(read_roles=_NOT_TECHNICIAN, write_roles=_MANAGER_ONLY),
    # Wagenbuch: append-only via recordCost, never a user write (ADR-029 read scope).
    "wagenbuch": Capability(read_roles=_NOT_TECHNICIAN, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "marketplace_publishing": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_I})),
    "sales_offers": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_S})),
    "sales_contracts": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_S})),
    "contract_lifecycle": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_S})),
    # Stock reservation: no direct user write — the sales contract lifecycle only (ADR-047).
    "stock_reservation": Capability(read_roles=_NOT_TECHNICIAN, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "commercial_figures": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_S})),
    "service_orders": Capability(read_roles=frozenset({_AS, _P, _F, _AU}), write_roles=frozenset({_AS})),
    "parts": Capability(read_roles=frozenset({_P, _AS, _AU}), write_roles=frozenset({_P})),
    "invoices": Capability(read_roles=frozenset({_F, _AU}), write_roles=frozenset({_F})),
    # Valuation: read was "Any role" (Anto, 2026-10-17); every role but the technician since KAN-869.
    "valuations": Capability(read_roles=_NOT_TECHNICIAN, write_roles=frozenset({_S, _I})),
    # KAN-253 (Anto, 2026-10-31, option C) — «Verwendung aufheben» clears a
    # stamp no signed deal stands behind: the dealer manager only.
    "valuation_use_reversal": Capability(read_roles=_NOT_TECHNICIAN, write_roles=_MANAGER_ONLY),
    # KAN-1435 (Anto, 2026-12-23): the Betrieb's own list «Abzüge», read wherever a car is valued.
    "valuation_deduction_presets": Capability(read_roles=_NOT_TECHNICIAN, write_roles=_MANAGER_ONLY),
    # C-C / KAN-41 — the configurator's entity, reached from every
    # commercial process: both Sales and Inventory write.
    "configurations": Capability(read_roles=_ANY, write_roles=frozenset({_S, _I})),
    # KAN-862 (Anto, 2026-12-02, «record only»): the workshop desk identifies a car without its VIN
    # in the configurator, so the role `aftersales` writes configurations in mode `record` — a used
    # car as it is — and never a `build` one. The configurator's routes ask this row for a
    # `record` configuration and «configurations» for a `build` one (`app/vehicle/api/configuration.py`).
    "record_configurations": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS, _I})),
    "audit_logs": Capability(read_roles=frozenset({_AU}), write_roles=_MANAGER_ONLY, manager_can_write=False),
    # --- dealer administration (D-A-01…D-A-41) -----------------------------
    # KAN-914 (D-A-46, D-A-49, D-A-51, ADR-470): what only a Verwaltung screen shows is read by the
    # Betriebs-Admin and staff, by no role. A row a work screen reads keeps its readers (locations,
    # labour rates, …); a work screen that needs one fact out of a closed row gets a read of its own.
    "dealership_settings": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),  # Dealership master data
    # KAN-914: the two settings every contact form reads — the contact groups in use and whether the
    # address search is on. Any role reads; the Betriebs-Admin writes the groups here and the
    # address search with the settings (`dealership_settings`).
    "contact_entry_settings": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY),
    "dealership_legal_identity": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "banking_details": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "locations": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY),
    "publishing_profile": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "branding": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "document_templates": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    # Number ranges: manager before first use, platform_admin only after
    # (A-RULE-3) — the freeze is the service's rule, not a matrix cell.
    "number_ranges": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "standard_texts": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    # KAN-1872 (PRD Time & Absence, «Who may do what»): fixed breaks and pattern templates.
    "worktime_settings": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    # The person and their superior read it too: checked in the endpoint (app/worktime/api/patterns.py).
    "working_patterns": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    # KAN-1873: a person's own time and absences, and those of the people one leads. Whose they are is
    # checked in the endpoint (app/worktime/api/absences.py); the auditor requests and decides nothing.
    "own_time": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS, _P, _I, _F, _T})),
    "team_time": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS, _P, _I, _F, _T})),
    # That a colleague is away; the category only as app/worktime/services/absence_views.py allows.
    "colleague_absence": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "labour_rates": Capability(read_roles=frozenset({_AS, _P, _F}), write_roles=_MANAGER_ONLY),
    # KAN-808 (Anto, 2026-11-25): the planner's resources and lists (S7) — aftersales and the manager read.
    "planner_resources": Capability(read_roles=frozenset({_AS}), write_roles=_MANAGER_ONLY),
    # KAN-963 (ADR-262): Parts' units, article groups and reasons — the desk, the parts store and the
    # auditor read; the manager writes (Dealer Administration, page «Werkstatt»).
    "parts_master_data": Capability(read_roles=frozenset({_AS, _P, _AU}), write_roles=_MANAGER_ONLY),
    # KAN-963 (ADR-262, section 3.19 «change articles and prices»; ruling 198): the desk, the parts
    # store and the auditor read articles and suppliers, the role parts and the manager change them —
    # the supplier's parts data included (ruling 204).
    "parts_articles": Capability(read_roles=frozenset({_AS, _P, _AU}), write_roles=frozenset({_P})),
    # KAN-963 (ADR-262, section 3.19 «see purchase prices and cost»): a reading right only — the desk,
    # the parts store, the auditor and the manager see an article's purchase price (and later a line's
    # cost); the technician sees no price (checks 152, 153). Prices are written under `parts_articles`.
    "parts_purchase_prices": Capability(
        read_roles=frozenset({_AS, _P, _AU}), write_roles=_MANAGER_ONLY, manager_can_write=False
    ),
    # KAN-809 (ruling 180, 24.11.2026): the planner page — whoever has the role aftersales decides
    # at the desk (changes, releases, blocks); the manager everything; the technician has his phone.
    "planner": Capability(read_roles=frozenset({_AS}), write_roles=frozenset({_AS})),
    # KAN-818: the service catalogue (S1) — aftersales reads (the desk puts a package onto a job),
    # the manager writes.
    "service_packages": Capability(read_roles=frozenset({_AS}), write_roles=_MANAGER_ONLY),
    # KAN-814 (ruling 180): the technician's phone — his jobs without prices and his own clock;
    # the manager everything. The desk reads clocks on the order (`service_orders`).
    "workshop_clock": Capability(read_roles=frozenset({_T}), write_roles=frozenset({_T})),
    # Connected accounts: the user himself links (a self check in the
    # endpoint); the manager sees provider/scopes/status and may revoke.
    "connected_accounts": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    # UI translations: everyone reads at runtime, only platform_admin writes.
    "ui_translations": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "recovery_actions": Capability(
        read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_read=False, manager_can_write=False
    ),
    # Notification preferences: the user himself, never the manager (self check in the endpoint).
    "notification_preferences": Capability(
        read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_read=False, manager_can_write=False
    ),
    # Send dialog: "any role with write on the document" — the document's
    # own capability gates the send; this row is the dialog itself.
    "contact_send_dialog": Capability(read_roles=_ANY, write_roles=frozenset({_S, _AS, _I, _P, _F})),
    "sending_identities": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "ai_prompts": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "legal_acceptance": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "data_export": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "status_page": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "configuration_restore": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "dealership_users": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "manager_flag": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    # KAN-914: the names, and only the names, of the Betrieb's Betriebs-Admins — a colleague at a
    # Verwaltung address reads whom to ask. Nobody writes it: the flag itself is `manager_flag`.
    "betriebs_admin_names": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    # WP-6 PR-1 — "visible only to users with the dealer manager flag".
    "integration_connections": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY),
    "integration_usage": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    # Module entitlements: the manager reads what the Betrieb bought; only platform_admin writes (D-A-04).
    "module_entitlements": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "setup_checklist": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "support_session_log": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    "staff_changes": Capability(read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_write=False),
    # --- platform_admin only ------------------------------------------------
    "dealer_groups": Capability(
        read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_read=False, manager_can_write=False
    ),
    "canonical_taxonomy": Capability(
        read_roles=_MANAGER_ONLY, write_roles=_MANAGER_ONLY, manager_can_read=False, manager_can_write=False
    ),
    # KAN-514 (Anto, 2026-10-31, option A) — the 25 reference lists every
    # form's dropdowns read: any role reads (GET /v1/reference-data stays
    # open), platform staff alone write. Split from canonical_taxonomy, whose
    # platform-only read stays for the taxonomy and the provider catalogue.
    "reference_lists": Capability(read_roles=_ANY, write_roles=_MANAGER_ONLY, manager_can_write=False),
}

# Rule 4 (Roles & Permissions): "auditor is read-only at the framework
# level, not per endpoint, so a new endpoint cannot accidentally grant it
# write access." Asserted once here, at import time, rather than trusted to
# hold by convention at every call site that adds a row above.
for _name, _capability in CAPABILITY_MATRIX.items():
    assert AccessRole.AUDITOR not in _capability.write_roles, (
        f"CAPABILITY_MATRIX['{_name}']: auditor must never hold write (Roles & Permissions rule 4)."
    )


# --- What a role may read is the Betrieb's setting (KAN-872, ADR-348) -----------------------


class ReadModule(str, enum.Enum):
    """The modules of the sidebar a Betrieb sets reading for, per role (KAN-872 Q1 A; the Dealer
    Administration PRD, «Read access per role»). Kontakte and Fahrzeuge are listed because the
    screen shows them, as fixed «immer lesbar» rows (Q3 A, ADR-348): no setting can close them."""

    STOCK = "stock"  # Bestand
    SALES = "sales"  # Verkauf
    VALUATIONS = "valuations"  # Bewertungen
    WORKSHOP = "workshop"  # Werkstatt
    CONTACTS = "contacts"  # Kontakte — always readable
    VEHICLES = "vehicles"  # Fahrzeuge — always readable


# The marks of the private figures (KAN-872 PR-3, ADR-370; the PRD's table «Read access per role»):
# a figure is withheld only when the reader has every module it names «ohne Preise» or closed — the
# looser setting decides (Anto, 24.12.2026, Q2): a figure the reader sees with prices in one of its
# modules is shown everywhere. A valuation is named by Bestand, Verkauf and Bewertungen alike; the
# margin and its cost basis by Bestand and Verkauf; the rest by its own module.
STOCK_FIGURE = PrivateFigure(ReadModule.STOCK)
SALES_FIGURE = PrivateFigure(ReadModule.SALES)
WORKSHOP_FIGURE = PrivateFigure(ReadModule.WORKSHOP)
MARGIN_FIGURE = PrivateFigure(ReadModule.STOCK, ReadModule.SALES)
VALUATION_FIGURE = PrivateFigure(ReadModule.STOCK, ReadModule.SALES, ReadModule.VALUATIONS)

ALWAYS_READABLE_MODULES: frozenset[ReadModule] = frozenset({ReadModule.CONTACTS, ReadModule.VEHICLES})
CONFIGURABLE_READ_MODULES: tuple[ReadModule, ...] = tuple(m for m in ReadModule if m not in ALWAYS_READABLE_MODULES)
# The rows of the setting: every functional role. Platform staff pass every gate and the manager
# flag is no row — the manager reads every module with prices, as the matrix gives him (ADR-348).
CONFIGURABLE_READ_ROLES: tuple[AccessRole, ...] = tuple(r for r in AccessRole if r is not AccessRole.PLATFORM_ADMIN)

# The matrix rows each switch covers (Q1 A: «each covers every matrix row of that module»). A row
# of no module here keeps the matrix's read cell for every Betrieb — Kontakte and Fahrzeuge
# (contacts, vehicle MDM, configurations) among them, since they are always readable. The
# technician's phone (`workshop_clock`) is his own work, not a read of the workshop: it stays the
# matrix's, so a technician keeps his phone whatever the workshop switch says (KAN-869 is his
# default, ADR-348). Administration rows served from platform's own routes (`labour_rates`, read
# by the desk and by finance) stay the matrix's too: they are Verwaltung's, not the module's. Every
# row listed has a non-empty `read_roles` (tests pin it): a stored
# «may read» opens a row to a role, never a manager-only one.
READ_MODULE_ROWS: dict[ReadModule, frozenset[str]] = {
    ReadModule.STOCK: frozenset(
        {
            "stock_items",
            "stock_acquisition",
            "stock_condition",
            "stock_vin_correction",
            "wagenbuch",
            "marketplace_publishing",
            "stock_reservation",
        }
    ),
    ReadModule.SALES: frozenset({"sales_offers", "sales_contracts", "contract_lifecycle", "commercial_figures"}),
    ReadModule.VALUATIONS: frozenset({"valuations", "valuation_use_reversal", "valuation_deduction_presets"}),
    ReadModule.WORKSHOP: frozenset(
        {
            "service_orders",
            "planner",
            "planner_resources",
            "service_packages",
            "parts",
            "parts_articles",
            "parts_master_data",
            "parts_purchase_prices",
        }
    ),
}
_MODULE_OF_ROW: dict[str, ReadModule] = {row: module for module, rows in READ_MODULE_ROWS.items() for row in rows}
# The licence each of those modules needs (PR-4): what its routers' `require_entitlement` names, held
# to them by `test_module_routers_carry_read_gate.py`. Kontakte and Fahrzeuge belong to no licence.
READ_MODULE_ENTITLEMENT: dict[ReadModule, ModuleCode] = {
    ReadModule.STOCK: ModuleCode.SALES,
    ReadModule.SALES: ModuleCode.SALES,
    ReadModule.VALUATIONS: ModuleCode.SALES,
    ReadModule.WORKSHOP: ModuleCode.AFTERSALES,
}
# A row that is itself a price: a stored setting opens it only «mit Preisen» (Q2 B — the purchase
# price and cost of parts are private figures). Hiding money fields inside a response is PR-3's.
PRICE_ROWS: frozenset[str] = frozenset({"parts_purchase_prices"})


@dataclasses.dataclass(frozen=True)
class ReadSetting:
    """One cell of the setting: «darf lesen» and «mit Preisen». `with_prices` never holds
    without `may_read`."""

    may_read: bool
    with_prices: bool


# Finanzen reads every figure (Anto, 24.12.2026: «Vor allem Finanzen, die müssen Zugriff auf alle
# Zahlen haben»): its cell is fixed at «darf lesen, mit Preisen» in every module, Werkstatt in full
# (its parts and their purchase prices included). Nothing is stored for it — neither «ohne Preise»
# nor a closed module can be, since both would take figures away (422 `finance_reads_every_figure`).
FIXED_READ_ROLES: frozenset[AccessRole] = frozenset({AccessRole.FINANCE})
_FULL_READ = ReadSetting(may_read=True, with_prices=True)


def fixed_read_setting(role: AccessRole) -> ReadSetting | None:
    """The cell no Betrieb can change for this role, or None for a role the Betrieb sets."""

    return _FULL_READ if role in FIXED_READ_ROLES else None


# The Betrieb's stored cells, by (role, module); a cell not stored is the default.
ReadSettings = Mapping[tuple[AccessRole, ReadModule], ReadSetting]
_NO_SETTINGS: ReadSettings = MappingProxyType({})


def _matrix_reads(role: AccessRole, row: str) -> bool:
    """Does the permission matrix alone let this role read the row — the one copy of that rule."""

    return CAPABILITY_MATRIX[row].read_roles is None or role in (CAPABILITY_MATRIX[row].read_roles or frozenset())


def default_read_setting(role: AccessRole, module: ReadModule) -> ReadSetting:
    """No stored cell: today's matrix (ADR-348). A role reads a module by default when it reads
    any of the module's rows, with prices; Kontakte and Fahrzeuge every role."""

    if module in ALWAYS_READABLE_MODULES:
        return ReadSetting(may_read=True, with_prices=True)
    fixed = fixed_read_setting(role)
    if fixed is not None:
        return fixed

    def matrix_reads(row: str) -> bool:
        return _matrix_reads(role, row)

    reads = any(matrix_reads(row) for row in READ_MODULE_ROWS[module])
    # «Mit Preisen» only when the matrix shows the role the module's private figures too (the
    # review of 2026-12-11; no role's default is «ohne Preise» since finance's cell is fixed,
    # 24.12.2026). A default may still read only part of a module
    # (`default_is_partial`); a stored «darf lesen» opens all of it (ADR-349).
    prices = reads and all(matrix_reads(row) for row in READ_MODULE_ROWS[module] & PRICE_ROWS)
    return ReadSetting(may_read=reads, with_prices=prices)


def default_is_partial(role: AccessRole, module: ReadModule) -> bool:
    """The default reads some rows of the module but not all (today on Werkstatt: parts and the
    auditor read the orders but not the planner; finance's fixed cell reads all). Stored, «darf lesen»
    opens every row — so the default is reported as partial, never as the same state as a stored
    «darf lesen» (ADR-349). Worked out from the matrix, never listed."""

    if module in ALWAYS_READABLE_MODULES or role in FIXED_READ_ROLES:
        return False
    rows = READ_MODULE_ROWS[module]
    reads = [_matrix_reads(role, r) for r in rows]
    return any(reads) and not all(reads)


def effective_read_setting(role: AccessRole, module: ReadModule, settings: ReadSettings) -> ReadSetting:
    if module in ALWAYS_READABLE_MODULES:
        return ReadSetting(may_read=True, with_prices=True)
    return fixed_read_setting(role) or settings.get((role, module)) or default_read_setting(role, module)


def _sees_everything(roles: frozenset[AccessRole], is_dealer_manager: bool) -> bool:
    return AccessRole.PLATFORM_ADMIN in roles or is_dealer_manager


def readable_modules(
    *, roles: frozenset[AccessRole], is_dealer_manager: bool, settings: ReadSettings = _NO_SETTINGS
) -> dict[ReadModule, bool]:
    """The modules these roles read in the Betrieb, each with whether prices are shown — the
    session's `readableModules`. A user with several roles reads a module if any of them may, with
    prices if any of those has them (ADR-348); the manager and platform staff read every module
    with prices."""

    out: dict[ReadModule, bool] = {}
    for module in ReadModule:
        if _sees_everything(roles, is_dealer_manager) or module in ALWAYS_READABLE_MODULES:
            out[module] = True
            continue
        cells = [effective_read_setting(role, module, settings) for role in roles if role in CONFIGURABLE_READ_ROLES]
        if any(cell.may_read for cell in cells):
            out[module] = any(cell.may_read and cell.with_prices for cell in cells)
    return out


def reads_module(
    module: ReadModule, *, roles: frozenset[AccessRole], is_dealer_manager: bool, settings: ReadSettings = _NO_SETTINGS
) -> bool:
    return module in readable_modules(roles=roles, is_dealer_manager=is_dealer_manager, settings=settings)


def _role_reads_row(role: AccessRole, capability: str, cap: Capability, settings: ReadSettings) -> bool:
    module = _MODULE_OF_ROW.get(capability)
    # A fixed cell reads as a stored «darf lesen, mit Preisen»: every row of the module with a
    # reader opens to the role (Finanzen reads Werkstatt in full).
    stored = (fixed_read_setting(role) or settings.get((role, module))) if module is not None else None
    if stored is None:
        return cap.read_roles is None or role in cap.read_roles
    if not stored.may_read or (capability in PRICE_ROWS and not stored.with_prices):
        return False
    return cap.read_roles is None or bool(cap.read_roles)


def _reads(
    cap: Capability,
    *,
    roles: frozenset[AccessRole],
    is_dealer_manager: bool,
    capability: str | None = None,
    settings: ReadSettings = _NO_SETTINGS,
) -> bool:
    if AccessRole.PLATFORM_ADMIN in roles:
        return True
    if capability is not None and capability in _MODULE_OF_ROW:
        if any(_role_reads_row(role, capability, cap, settings) for role in roles):
            return True
    elif cap.read_roles is None or roles & cap.read_roles:
        return True
    return cap.manager_can_read and is_dealer_manager


def may_read(
    capability: str,
    *,
    roles: frozenset[AccessRole],
    is_dealer_manager: bool,
    settings: ReadSettings = _NO_SETTINGS,
) -> bool:
    """The read cell for these roles — the one rule `require_read` enforces, for a route that
    shows part of a record only to who may read another row (KAN-963: an article's purchase price
    behind `parts_purchase_prices`). `settings` are the Betrieb's stored cells
    (`read_settings_of`); without them, the defaults."""

    return _reads(
        CAPABILITY_MATRIX[capability],
        roles=roles,
        is_dealer_manager=is_dealer_manager,
        capability=capability,
        settings=settings,
    )


@dataclasses.dataclass(frozen=True)
class SessionModule:
    """A module as the session reads it: with prices or not, and the rows of it this user may not
    read all the same (a partial default, or the price row of a module «ohne Preise»)."""

    module: ReadModule
    with_prices: bool
    unreadable_rows: tuple[str, ...]


def session_modules(
    *, roles: frozenset[AccessRole], is_dealer_manager: bool, settings: ReadSettings, entitlements: Collection[str]
) -> list[SessionModule]:
    """The session's `readableModules` (KAN-872 PR-4): what `readable_modules` gives these roles,
    without a module the Betrieb is not licensed for — its routes answer 404 to everyone, the
    manager included, so no menu may offer it. The gates themselves ask the licence on their own."""

    out: list[SessionModule] = []
    readable = readable_modules(roles=roles, is_dealer_manager=is_dealer_manager, settings=settings)
    for module, with_prices in readable.items():
        licence = READ_MODULE_ENTITLEMENT.get(module)
        if licence is not None and licence.value not in entitlements:
            continue
        unreadable = tuple(
            row
            for row in sorted(READ_MODULE_ROWS.get(module, frozenset()))
            if not may_read(row, roles=roles, is_dealer_manager=is_dealer_manager, settings=settings)
        )
        out.append(SessionModule(module=module, with_prices=with_prices, unreadable_rows=unreadable))
    return out


# Reads a Betrieb's stored cells. Registered by platform at import time
# (app.platform.organisation.services.role_read_access): core never imports a bounded context, so
# the setting arrives as a callback, the way the entitlement version reader below does.
ReadSettingsReader = Callable[[Session, uuid.UUID], ReadSettings]
_read_settings_reader: ReadSettingsReader | None = None
_READ_SETTINGS_MEMO = "nexotec.read_settings"


def set_read_settings_reader(reader: ReadSettingsReader) -> None:
    global _read_settings_reader
    _read_settings_reader = reader


def read_settings_of(db: Session, principal: Principal) -> ReadSettings:
    """The stored cells of the principal's active Betrieb — none read for the manager and platform
    staff, who read everything whatever they say."""

    if _sees_everything(principal.roles, principal.is_dealer_manager):
        return _NO_SETTINGS
    if _read_settings_reader is None:
        raise RuntimeError("read settings: no reader registered (platform not loaded)")
    # One read per session and Betrieb: the module gate, the row gate and a route's own price
    # check (an article line's cost, a part's purchase price) share it, so a request asks the
    # table once (the statement ceilings, KAN-996/KAN-1039). A write of a cell forgets it.
    memo = db.info.setdefault(_READ_SETTINGS_MEMO, {})
    if principal.tenant_id not in memo:
        memo[principal.tenant_id] = _read_settings_reader(db, principal.tenant_id)
    return memo[principal.tenant_id]


def forget_read_settings(db: Session, dealership_id: uuid.UUID) -> None:
    """Drop the session's memo of a Betrieb's stored cells — called by the writer of a cell."""

    db.info.get(_READ_SETTINGS_MEMO, {}).pop(dealership_id, None)


def principal_read_settings(
    principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
) -> ReadSettings:
    """Dependency: the active Betrieb's stored cells, read once per request (FastAPI caches a
    dependency within one request, so the module gate and the row gate share the read)."""

    return read_settings_of(db, principal)


def require_read(capability: str):
    """Dependency factory: `Depends(require_read("contacts"))`. A row of a module the Betrieb sets
    reading for (`READ_MODULE_ROWS`) asks the Betrieb's setting; every other row the matrix."""

    cap = CAPABILITY_MATRIX[capability]

    if capability not in _MODULE_OF_ROW:

        def _check(principal: Principal = Depends(get_current_principal)) -> Principal:
            if _reads(cap, roles=principal.roles, is_dealer_manager=principal.is_dealer_manager):
                return principal
            raise ForbiddenError(f"Not permitted to read '{capability}'.")

        return _check

    def _check_setting(
        principal: Principal = Depends(get_current_principal),
        settings: ReadSettings = Depends(principal_read_settings),
    ) -> Principal:
        if _reads(
            cap,
            roles=principal.roles,
            is_dealer_manager=principal.is_dealer_manager,
            capability=capability,
            settings=settings,
        ):
            return principal
        raise ForbiddenError(f"Not permitted to read '{capability}'.")

    return _check_setting


def require_module_read(module: ReadModule):
    """Dependency factory for a router of a module the Betrieb sets reading for:
    `APIRouter(dependencies=[Depends(require_entitlement(...)), Depends(require_module_read(ReadModule.X))])`.

    A role that may not read the module gets 403 on every route of it, the writes included
    (ADR-348) — the setting never grants a write (writing stays the matrix's), it closes the
    module. Declared after the entitlement gate, so a module switched off stays 404 (D-A-04).
    By default every role that writes a row of the module also reads one, so the gate changes
    nothing until the Betrieb stores a cell."""

    if module in ALWAYS_READABLE_MODULES:
        raise ValueError(f"{module.value} is always readable; it has no gate.")

    def _check(
        principal: Principal = Depends(get_current_principal),
        settings: ReadSettings = Depends(principal_read_settings),
        _figures: None = Depends(withhold_private_figures),
    ) -> Principal:
        if reads_module(module, roles=principal.roles, is_dealer_manager=principal.is_dealer_manager, settings=settings):
            return principal
        raise ForbiddenError(f"Not permitted to read the module '{module.value}'.")

    return _check


def modules_without_prices(
    *, roles: frozenset[AccessRole], is_dealer_manager: bool, settings: ReadSettings = _NO_SETTINGS
) -> frozenset[ReadModule]:
    """The modules whose private figures these roles never receive (KAN-872 PR-3, ADR-370): read
    «ohne Preise», or not read at all. A figure is withheld only when every module its mark names is
    in this set (the looser setting decides): a figure of one module, closed, stays withheld on
    another module's route. Empty for the manager and platform staff."""

    readable = readable_modules(roles=roles, is_dealer_manager=is_dealer_manager, settings=settings)
    return frozenset(module for module in ReadModule if not readable.get(module, False))


async def withhold_private_figures(
    principal: Principal = Depends(get_current_principal),
    settings: ReadSettings = Depends(principal_read_settings),
) -> None:
    """Sub-dependency of every module's read gate: puts the modules whose figures this request
    withholds on the request's context (`app.core.private_figures`). Async on purpose — FastAPI
    awaits it in the request's own task, where the response is serialised; a sync dependency runs
    in a worker thread whose context the response never sees."""

    withhold_figures_of(
        modules_without_prices(roles=principal.roles, is_dealer_manager=principal.is_dealer_manager, settings=settings)
    )


def may_write(capability: str, *, roles: frozenset[AccessRole], is_dealer_manager: bool) -> bool:
    """The matrix's write cell for these roles — the one rule `require_write`
    enforces and `writable_capabilities` reports."""

    cap = CAPABILITY_MATRIX[capability]
    if AccessRole.PLATFORM_ADMIN in roles:
        return True
    if roles & cap.write_roles:
        return True
    return cap.manager_can_write and is_dealer_manager


def writable_capabilities(
    *, roles: frozenset[AccessRole], is_dealer_manager: bool, settings: ReadSettings = _NO_SETTINGS
) -> list[str]:
    """KAN-430 (Anto, 2026-10-30, option A): the matrix rows these roles may
    write, for the SPA to hide an action the user's role may never use —
    computed here so the frontend never keeps a second role table. The
    server's gates stay the authority. A row of a module the Betrieb's
    setting closes to these roles is left out (KAN-872): `require_module_read`
    refuses every route of it, writes included; so is a row of a module they read
    only «ohne Preise» (`require_write` refuses it). By default every writer of
    such a row reads its module with prices, so without stored cells the list is
    the matrix's."""

    readable = readable_modules(roles=roles, is_dealer_manager=is_dealer_manager, settings=settings)
    return sorted(
        name
        for name in CAPABILITY_MATRIX
        if may_write(name, roles=roles, is_dealer_manager=is_dealer_manager)
        and (name not in _MODULE_OF_ROW or readable.get(_MODULE_OF_ROW[name], False))
    )


def refuse_unless_may_write(capability: str, *, principal: Principal, settings: ReadSettings) -> None:
    """403 unless this principal may write the row: the matrix, and the row's module read with prices.

    `require_write` is this as a route's dependency. A route calls it itself only where the row depends
    on what it has loaded: a sales document is sent with the right of the deal it belongs to (KAN-1841).

    A row of a module the Betrieb sets reading for is written only by who reads that module with
    prices (KAN-872, ADR-370 as amended 2026-12-25): a person whose only open reading of the module
    is «ohne Preise» receives its private figures as null and would send them back on a save,
    erasing the real ones — so every write of the module answers 403 for them. A single role that
    writes the module can never be set «ohne Preise» (422 `read_without_prices_writer`); this closes
    the case of two roles, a reader «ohne Preise» beside a writer whose cell is closed."""

    if not may_write(capability, roles=principal.roles, is_dealer_manager=principal.is_dealer_manager):
        raise ForbiddenError(f"Not permitted to write '{capability}'.")
    module = _MODULE_OF_ROW.get(capability)
    if module is None:
        return
    readable = readable_modules(roles=principal.roles, is_dealer_manager=principal.is_dealer_manager, settings=settings)
    if not readable.get(module, False):
        raise ForbiddenError(f"Not permitted to write '{capability}': the module '{module.value}' is read without prices.")


def require_write(capability: str):
    """Dependency factory: `Depends(require_write("contacts"))` (`refuse_unless_may_write`). The Betrieb's
    read settings are read only for a row of a module that has them."""

    CAPABILITY_MATRIX[capability]  # an unknown row fails at import, as before

    if capability not in _MODULE_OF_ROW:

        def _check(principal: Principal = Depends(get_current_principal)) -> Principal:
            refuse_unless_may_write(capability, principal=principal, settings=_NO_SETTINGS)
            return principal

        return _check

    def _check_module(
        principal: Principal = Depends(get_current_principal),
        settings: ReadSettings = Depends(principal_read_settings),
    ) -> Principal:
        refuse_unless_may_write(capability, principal=principal, settings=settings)
        return principal

    return _check_module


# --- Banking details (KAN-203, ADR-100) ------------------------------------------------------

# The "Banking details" row is the one in-tenant capability whose refusal is a
# 404, not a 403 (Anto, 2026-10-24): for a salesperson or a technician the
# Betrieb's bank accounts do not exist — not the IBAN, not the holder, not
# the fact that any are on file (an IBAN in a screenshot is a fraud vector;
# so is "there is a second account for vehicle purchasing"). Reads and writes
# alike, so a write probe cannot tell more than a read does. Platform staff
# pass as everywhere. Since KAN-914 (D-A-51) finance and the auditor are
# refused like every other role: bank accounts are the Betriebs-Admin's.
_BANKING = "banking_details"


def _banking_denied() -> NotFoundError:
    return NotFoundError("Not found.")


def require_banking_read():
    """Dependency: a banking read — the manager or platform staff; 404 for anyone else."""

    cap = CAPABILITY_MATRIX[_BANKING]

    def _check(principal: Principal = Depends(get_current_principal)) -> Principal:
        if AccessRole.PLATFORM_ADMIN in principal.roles:
            return principal
        if principal.roles & (cap.read_roles or frozenset()):
            return principal
        if cap.manager_can_read and principal.is_dealer_manager:
            return principal
        raise _banking_denied()

    return _check


def require_banking_write():
    """Dependency: a banking write — the manager or platform staff; 404 for anyone else."""

    cap = CAPABILITY_MATRIX[_BANKING]

    def _check(principal: Principal = Depends(get_current_principal)) -> Principal:
        if AccessRole.PLATFORM_ADMIN in principal.roles:
            return principal
        if principal.roles & cap.write_roles:
            return principal
        if cap.manager_can_write and principal.is_dealer_manager:
            return principal
        raise _banking_denied()

    return _check


# --- Module entitlements (D-A-04, KAN-198) -------------------------------------------------

# Reads a dealership's current `entitlements_version`, or None when no such
# dealership exists. Registered by platform at import time
# (app.platform.organisation.services.entitlement): core never imports a bounded context,
# so the one piece of platform state the gate needs arrives as a callback.
EntitlementVersionReader = Callable[[Session, uuid.UUID], int | None]
_entitlement_version_reader: EntitlementVersionReader | None = None


def set_entitlement_version_reader(reader: EntitlementVersionReader) -> None:
    global _entitlement_version_reader
    _entitlement_version_reader = reader


def reaches_work_of(principal: Principal, dealership_id: uuid.UUID) -> bool:
    """Whether Nexotec staff may see a Betrieb's **work** in this session — its orders, articles and
    planner, and with them the names of its customers and suppliers (D-A-52; KAN-1705, KAN-1711;
    ADR-496). The one statement of that rule: the module gates below ask it for a whole route, a
    Verwaltung answer that names a contact asks it for that field (the agreed labour rates).

    From their own session staff reach a Betrieb's Verwaltung and none of its work: nobody at the
    dealer allowed the look and no log says it happened. In a support session (`acting_for`; D-A-05,
    D-A-24) they act for one person of one Betrieb and reach the work of that Betrieb, no other's.
    True for everyone who is not staff: their token and the tenant match decide, not this."""

    if AccessRole.PLATFORM_ADMIN not in principal.roles:
        return True
    return principal.acting_for is not None and principal.tenant_id == dealership_id


def _refuse_staff_in_a_betriebs_work(request: Request, principal: Principal) -> None:
    """The module gates' half of `reaches_work_of`: 404 for staff on a working route whose path names
    the Betrieb (`/dealerships/{dealership_id}/…`). `require_tenant_match` lets staff through for any
    Betrieb named there, so without this the modules of the token's own tenant would open another
    Betrieb's work. A route that names no Betrieb reads the token's tenant and is not asked."""

    named = request.path_params.get("dealership_id")
    if named is None:
        return
    try:
        dealership_id = uuid.UUID(str(named))
    except ValueError:
        return  # no id at all: the route's own validation answers 422
    if not reaches_work_of(principal, dealership_id):
        raise NotFoundError("Not found.")


def _require_module_of_the_token(db: Session, principal: Principal, modules: Collection[ModuleCode]) -> Principal:
    """The token's `entitlements` claim names one of `modules` and is current: 401 when the Betrieb's
    entitlements changed since it was minted, 404 when it names none of them."""

    if _entitlement_version_reader is None:
        raise RuntimeError("The entitlement gate has no version reader registered (platform not loaded)")
    current = _entitlement_version_reader(db, principal.tenant_id)
    if current is not None and current != principal.entitlements_version:
        raise UnauthorizedError("Your session is out of date — sign in again.")
    if not any(module.value in principal.entitlements for module in modules):
        raise NotFoundError("Not found.")
    return principal


def require_entitlement(module: ModuleCode):
    """Dependency factory: `APIRouter(dependencies=[Depends(require_entitlement(ModuleCode.SALES))])`.

    The entitlement gate runs before any role check (D-A-04): an unlicensed
    module is 404 for everyone — the manager and platform staff acting for a
    dealer included — so nothing confirms the module exists. The token's
    `entitlements` claim decides; a token minted before the Betrieb's
    entitlements last changed (its `ent_v` differs from the dealership's
    `entitlements_version`) is refused with 401 so the client signs in again
    and receives the current set (Anto, 2026-10-17). A dealership that no
    longer exists has no version to compare against; its token cannot read
    anything tenant-scoped anyway.

    This is the gate of a module's **work**. Where the path names the Betrieb,
    platform staff get 404 outside a support session, whatever modules their
    token carries (`reaches_work_of`; KAN-1711, ADR-496). A module's own
    screens of Verwaltung carry `require_administration_entitlement` instead.
    """

    def _check(
        request: Request, principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
    ) -> Principal:
        _refuse_staff_in_a_betriebs_work(request, principal)
        return _require_module_of_the_token(db, principal, (module,))

    return _check


# Reads the modules a dealership holds right now. Registered by platform at import time beside the
# version reader above (app.platform.organisation.services.entitlement), for the one gate that asks
# about a Betrieb other than the token's.
ActiveModulesReader = Callable[[Session, uuid.UUID], frozenset[str]]
_active_modules_reader: ActiveModulesReader | None = None


def set_active_modules_reader(reader: ActiveModulesReader) -> None:
    global _active_modules_reader
    _active_modules_reader = reader


def require_administration_entitlement(module: ModuleCode):
    """`require_entitlement` for a module's own screens of **Verwaltung**, whose routes name the
    Betrieb in the path (`/dealerships/{dealership_id}/…`): the planner's resources, the service
    catalogue, the parts master data (KAN-914 part 2, criterion 15; ADR-472) and the valuations'
    deductions (KAN-1435).

    Platform staff commission a customer's Betrieb from their own session, whose tenant is Nexotec's
    and holds no module (D-A-52: no switch, no dealer token). For them the modules of the Betrieb in
    the path decide, read live: 404 when it does not hold the module, as for its own people (D-A-04).
    Everyone else is judged exactly as by `require_entitlement`, by the token — the path opens
    nothing for a dealer user.

    A dependency of its own, never a branch inside `require_entitlement`: that one also stands on
    routes with the Betrieb in the path that are work, not Verwaltung (the parts articles and
    suppliers, the planner's day), and shuts those to staff (KAN-1711). Which routers carry this gate is
    pinned in tests/architecture/test_sales_routers_carry_entitlement_gate.py; another one is an ADR."""

    def _check(
        dealership_id: uuid.UUID = Path(),
        principal: Principal = Depends(get_current_principal),
        db: Session = Depends(get_db),
    ) -> Principal:
        if AccessRole.PLATFORM_ADMIN not in principal.roles:
            return _require_module_of_the_token(db, principal, (module,))
        if _active_modules_reader is None:
            raise RuntimeError("require_administration_entitlement: no module reader registered (platform not loaded)")
        if module.value not in _active_modules_reader(db, dealership_id):
            raise NotFoundError("Not found.")
        return principal

    return _check


def require_any_entitlement(*modules: ModuleCode):
    """`require_entitlement` for a surface two modules share: the route opens when the Betrieb
    holds **any** of `modules`, and is 404 for everyone otherwise — the same gate, the same
    stale-token 401, run before any role check (D-A-04).

    KAN-862 (Anto, 2026-12-02, option 1; ADR-242 amended): the configurator — configuration and
    identification — opens to Sales or Aftersales, because a workshop order identifies a car
    without its VIN through it. A new two-module surface is an ADR, never a habit
    (tests/architecture/test_sales_routers_carry_entitlement_gate.py names each one)."""

    if len(modules) < 2:
        raise ValueError("require_any_entitlement names two modules or more; one is require_entitlement.")

    def _check(
        request: Request, principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
    ) -> Principal:
        _refuse_staff_in_a_betriebs_work(request, principal)
        return _require_module_of_the_token(db, principal, modules)

    return _check


def holds_entitlement(db: Session, principal: Principal, module: ModuleCode) -> bool:
    """Whether `principal` may see `module`'s data embedded in another
    module's response (KAN-378): the token carries the module and was minted
    under the Betrieb's current entitlements — `require_entitlement`'s test,
    answered as a yes/no for a field instead of a 404/401 for the route."""

    if _entitlement_version_reader is None:
        raise RuntimeError("holds_entitlement: no entitlement version reader registered (platform not loaded)")
    current = _entitlement_version_reader(db, principal.tenant_id)
    if current is not None and current != principal.entitlements_version:
        return False
    return module.value in principal.entitlements
