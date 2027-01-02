"""KAN-1282 / KAN-1279 / KAN-1601: rule passages moved out of the full-stack sales scenario by audience.

Each moved ruling must still load on the files it governs (`rule_budget.Rule.loads_for`, as Claude Code
reads the `paths` globs), exist in exactly one rule file, and stay out of the files an offer-workspace
ticket reads.
"""

import re
from pathlib import Path

import pytest

from scripts import rule_budget

RULES = Path(rule_budget.ROOT) / rule_budget.RULES_DIR

# (rule file, a sentence of the moved ruling, files it governs)
MOVED = [
    (
        "valuation-trade-in-contract.md",
        "**A contract consumes its trade-in valuation at confirmation**",
        [
            "app/sales/services/contract.py",
            "app/sales/services/contract_compensation.py",
            "app/sales/services/contract_reopen.py",
            "app/sales/services/valuation_carry.py",
            "app/valuation/services/contract_carry.py",
            "app/valuation/public.py",
            "tests/sales/test_sales_trade_in_lock.py",
            "tests/valuation/test_valuation_contract_carry.py",
        ],
    ),
    # Not moved (review of 2026-12-21): `trade_in.py` writes the carry rows for a pending contract.
    (
        "valuation-trade-in.md",
        "**Valuation answers from its own `valuation_contract_carry` rows, never by asking Sales**",
        [
            "app/sales/services/trade_in.py",
            "app/sales/services/valuation_carry.py",
            "app/sales/services/contract_reopen.py",
            "app/valuation/services/contract_carry.py",
        ],
    ),
    (
        "valuation-trade-in-contract.md",
        "**The signing hands the buyer over**",
        ["app/valuation/services/contract_carry.py", "app/valuation/api/valuations.py"],
    ),
    (
        "ui-i18n-kit.md",
        "it takes required\n  labels, so `tsc` refuses a caller without translations",
        [
            "frontend/apps/dms/src/shared/grid/useDataGridLabels.ts",
            "frontend/apps/dms/src/i18n/kitLabels.render.test.tsx",
            "frontend/packages/ui-kit/src/kitLabels.render.test.tsx",
            "frontend/packages/ui-kit/src/test/frenchLabels.ts",
        ],
    ),
    (
        "ui-i18n-address.md",
        "fields use the **short imperative** (Anto, 2026-12-15, KAN-1108 option A)",
        [
            "frontend/apps/dms/src/i18n/locales/it/offerWorkspace.json",
            "frontend/apps/dms/src/i18n/locales/fr/offerWorkspace.json",
            "frontend/apps/dms/src/i18n/italianShortForm.test.ts",
        ],
    ),
    # KAN-1563: the contract page's own rules out of sales-screens.md (the scenario's file).
    (
        "sales-contract-screens.md",
        "**«Rechnung anfordern»** is the contract page's primary action on a confirmed contract",
        [
            "frontend/apps/dms/src/modules/sales/pages/ContractDetailPage.tsx",
            "frontend/apps/dms/src/modules/sales/components/contract-detail/RequestInvoiceDialog.tsx",
            "frontend/apps/dms/src/modules/sales/components/contract-detail/ConfirmContractDialog.tsx",
        ],
    ),
    # KAN-1649's batch: the seller, the list and the pricing inputs out of the scenario (481 bytes were left).
    (
        "sales-owner.md",
        "`owner_user_id` + label on offer, contract and deal (rule 2)",
        [
            "app/sales/services/ownership.py",
            "app/sales/services/deal_projection.py",
            "tests/sales/test_sales_owner.py",
            "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealOwnerSelect.tsx",
            "frontend/apps/dms/src/modules/sales/components/dealRowMenu.tsx",
        ],
    ),
    (
        "sales-list.md",
        "**The Sales list's search finds a deal by its cancelled contract**",
        [
            "app/sales/services/deal.py",
            "app/sales/api/deals.py",
            "tests/sales/test_kan1788_sales_list_finds_a_cancelled_contracts_offer.py",
            "frontend/apps/dms/src/modules/sales/pages/SalesListPage.tsx",
            "frontend/apps/dms/src/modules/sales/salesViews.ts",
        ],
    ),
    (
        "ui-number-fields.md",
        "**The five pricing inputs of a deal never send a negative figure**",
        [
            "frontend/apps/dms/src/shared/useDebouncedNumberField.ts",
            "frontend/apps/dms/src/modules/sales/components/PriceBuildUp.tsx",
            "frontend/apps/dms/src/modules/sales/components/deal-workspace/DealLeasingContainer.tsx",
        ],
    ),
    # KAN-1643: what a stock purchase teaches the vehicle record out of vehicle-mdm.md, over its byte budget.
    (
        "vehicle-stock-purchase.md",
        "**A stornoed car booked again** has its record, so no `vin_assigned`",
        [
            "app/vehicle/services/stock_purchase_record.py",
            "app/vehicle/consumers.py",
            "app/inventory/services/pipeline.py",
            "app/inventory/services/purchase.py",
            "scripts/backfill_vehicle_record_from_stock_purchase.py",
        ],
    ),
    # KAN-1303: browse and the catalogue grid out of vehicle-catalogue.md, which sat at its byte budget.
    (
        "vehicle-catalogue-browse.md",
        "**The drill-down is model → generation → filters**",
        [
            "app/vehicle/services/catalogue_browse.py",
            "app/vehicle/api/catalogue.py",
            "tests/vehicle/test_catalogue_browse.py",
            "tests/architecture/test_catalogue_browse_asks_the_provider_at_most_once.py",
            "frontend/apps/dms/src/modules/vehicle/components/catalogue/CatalogueBrowseGrid.tsx",
            "frontend/apps/dms/src/i18n/locales/de/catalogueBrowse.json",
        ],
    ),
    (
        "vehicle-catalogue-browse.md",
        "**«Baujahr bis»** in the catalogue grid",
        [
            "app/vehicle/services/catalogue_grid.py",
            "app/vehicle/services/catalogue_tree.py",
            "tests/vehicle/test_kan461_catalogue_grid.py",
            "frontend/apps/dms/src/modules/vehicle/catalogueOptions.ts",
        ],
    ),
    # KAN-1265 PR 12b: the purchase on the car page out of inventory-car-page.md, which went over its byte budget.
    (
        "inventory-car-purchase.md",
        "**«Einkauf erfassen» on the page (KAN-1265 PR 10, ADR-429",
        [
            "frontend/apps/dms/src/modules/stock/components/stock-detail/CarPurchaseInPlace.tsx",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/CarPurchaseInPlace.render.test.tsx",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/StockDetailContent.tsx",
            "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.purchaseInPlace.render.test.tsx",
        ],
    ),
    (
        "inventory-car-purchase.md",
        "**«Konfiguration prüfen» (KAN-1265 PR 11",
        [
            "frontend/apps/dms/src/modules/stock/components/stock-detail/PurchaseConfigurationPart.tsx",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/purchaseConfigurationChanges.ts",
        ],
    ),
    (
        "inventory-car-purchase.md",
        "**«Technische Angaben» (KAN-1265 PR 12b, ADR-432",
        [
            "frontend/apps/dms/src/modules/stock/components/stock-detail/PurchaseTechnicalPart.tsx",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/usePurchaseTechnical.ts",
            "frontend/apps/dms/src/i18n/locales/de/stockDetail.purchase.json",
            "tests/inventory/test_kan1265_take_over.py",
        ],
    ),
    # KAN-1601: what an offer-workspace ticket's column migration, number, car and grid do not need.
    (
        "migrations-models.md",
        "**Concurrent upgrades are serialised for the whole run**",
        [
            "alembic/env.py",
            "scripts/check_concurrent_alembic_upgrade.py",
            "tests/test_migration_lock_spans_autocommit_blocks.py",
            "alembic/versions/integration/d8e3f5a1c7b4_kan777_call_log_connection_created_at_index.py",
            "alembic/versions/core/9e4c2a7b1f63_kan1129_drop_plate_read_audit_index.py",
        ],
    ),
    (
        "migrations-models.md",
        "**Enum columns are `StoredEnum`**",
        [
            "app/core/enum_type.py",
            "app/core/outbox_model.py",
            "app/sales/models/offer.py",
            "app/platform/identity/models/auth_session.py",
            "tests/test_migrated_enum_checks.py",
            "tests/core/test_stored_enum.py",
            "tests/architecture/test_enum_columns_use_stored_enum.py",
        ],
    ),
    (
        "migrations-models.md",
        "**An index behind a word sort**",
        [
            "app/core/text_collation.py",
            "app/contact/models/contact.py",
            "app/vehicle/models/catalogue_tree.py",
            "app/sales/models/deal.py",
            "alembic/env.py",
            "alembic/versions/core/f2b6d9c4a1e3_text_sort_collation_kan_740.py",
            "tests/schema_diff_support.py",
            "tests/test_migrated_schema_matches_models.py",
            "tests/architecture/test_text_sort_indexes_use_the_collation.py",
        ],
    ),
    (
        "migrations-seeds.md",
        "**A migration's seed rows are literals in the migration**",
        [
            "app/platform/reference_data_seed/holidays.py",
            "app/platform/reference_data_seed/countries.csv",
            "app/platform/services/standard_text_seed.py",
            "app/platform/identity/services/notification_catalogue.py",
            "alembic/versions/platform/994244560c8a_kan216_staff_notifications.py",
            "alembic/versions/integration/815265b3a7c8_seed_dat_provider.py",
            "tests/architecture/test_migration_seed_sources_are_frozen.py",
            "tests/platform/test_migrated_notification_catalogue.py",
        ],
    ),
    (
        "ui-i18n-endonyms.md",
        "**The one exception to translated text: the four language endonyms**",
        [
            "frontend/apps/dms/src/i18n/languageEndonyms.ts",
            "frontend/apps/dms/src/architecture/language-endonyms-one-list.test.ts",
            "frontend/apps/dms/src/shared/PhoneShellMenu.tsx",
            "frontend/apps/dms/src/modules/contact/components/contact-detail/HistoryTab.tsx",
            "frontend/apps/dms/src/modules/contact/contactOptions.ts",
            "frontend/apps/dms/src/modules/contact/columns/contactListColumns.tsx",
            "frontend/apps/dms/src/modules/admin/components/business/CorrespondenceSection.tsx",
            "frontend/apps/dms/src/modules/admin/components/settings/SettingCell.tsx",
            "frontend/apps/dms/src/modules/admin/pages/ReferenceDataPage.tsx",
            "frontend/apps/dms/src/modules/admin/pages/PlatformStatusPage.tsx",
            "frontend/apps/dms/src/modules/admin/pages/PlatformLegalDocumentsPage.tsx",
        ],
    ),
    (
        "vehicle-configurator-paid-extras.md",
        "the read's `priceLines`, what a `build`",
        [
            "app/vehicle/api/configuration.py",
            "app/vehicle/services/configuration_host.py",
            "frontend/apps/dms/src/modules/vehicle/components/configurator/ConfigurationPaidExtras.tsx",
            "frontend/apps/dms/src/modules/vehicle/components/configurator/configurationHosts.test.ts",
            "frontend/apps/dms/src/modules/vehicle/paidExtras.ts",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/PurchaseConfigurationPart.tsx",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/DetailsTab.tsx",
        ],
    ),
    (
        "ui-grid-toolbar.md",
        "**The toolbar line** (ADR-377 (1), ADR-396; kit `GridToolbar`",
        [
            "frontend/packages/ui-kit/src/datagrid/GridToolbar.tsx",
            "frontend/packages/ui-kit/src/components/KeyFigureLine.tsx",
            "frontend/apps/dms/src/shared/grid/useGridToolbarLabels.ts",
            "frontend/apps/dms/src/modules/sales/pages/SalesListPage.tsx",
            "frontend/apps/dms/src/modules/stock/pages/StockListPage.tsx",
            "frontend/apps/dms/src/modules/stock/components/GroupStockGrid.tsx",
            "frontend/apps/dms/src/modules/vehicle/components/catalogue/BrandsAdmin.tsx",
            "frontend/apps/dms/src/modules/admin/components/supportSessions/SupportSessionLogGrid.tsx",
            "frontend/apps/dms/src/modules/admin/components/translations/UiStringsPanel.tsx",
            "frontend/apps/dms/src/modules/admin/components/translations/MissingTranslationsCard.tsx",
            "frontend/apps/dms/src/modules/admin/components/translations/StandardTextSeedsPanel.tsx",
            "frontend/apps/dms/src/modules/admin/pages/UsersListPage.tsx",
            "frontend/apps/dms/src/modules/admin/pages/ReferenceDataPage.tsx",
            "frontend/apps/dms/src/modules/admin/pages/StandardTextsPage.tsx",
            "frontend/apps/dms/src/modules/admin/pages/IntegrationPlatformView.tsx",
        ],
    ),
    # The global search out of ui-shell.md, which crossed its byte budget when KAN-872 and KAN-1332 met.
    (
        "ui-shell-search.md",
        "**Global search (⌘K) covers every kind** (KAN-922, ADR-255)",
        [
            "frontend/apps/dms/src/layout/DmsShell.tsx",
            "frontend/apps/dms/src/layout/DmsShell.globalSearchAllKinds.render.test.tsx",
            "frontend/packages/ui-kit/src/shell/GlobalSearch.tsx",
        ],
    ),
    (
        "sales-contracts.md",
        "**What is agreed after signing** lives in rows beside the contract",
        [
            "app/sales/models/contract_handover.py",
            "app/sales/services/contract_handover.py",
            "app/sales/schemas/contract.py",
            "app/sales/api/contracts.py",
            "tests/sales/test_kan1375_contract_handover.py",
            "tests/sales/test_kan1563_confirm_signing_and_delivery.py",
        ],
    ),
    # «VIN korrigieren» out of aftersales-car-before-vin.md, over its byte budget once KAN-935 and KAN-942 met.
    (
        "aftersales-vin-correction.md",
        "**Whose arrival it is: one rule**",
        [
            "app/aftersales/services/vin_correction.py",
            "app/aftersales/services/vin_correction_car.py",
            "app/vehicle/services/configuration_vin_correction.py",
            "app/vehicle/services/service_stay_readings.py",
            "tests/aftersales/test_kan935_whose_arrival.py",
            "tests/vehicle/test_kan935_configuration_vin_correction.py",
            "frontend/apps/dms/src/modules/aftersales/components/order-detail/VinCorrectionDialog.tsx",
            "frontend/apps/dms/src/modules/aftersales/components/order-detail/useVinCorrectionOrders.ts",
        ],
    ),
    (
        "tests-architecture.md",
        "`test_kan1048_sqlite_lane_markers.py` finds a bare `DISABLE TRIGGER`",
        ["tests/architecture/test_kan1048_sqlite_lane_markers.py"],
    ),
    # KAN-1662: inventory.md and vehicle-mdm.md were nearly full (11,620 and 11,098 of 12,000 bytes on main, 29.12.2026).
    (
        "inventory-money.md",
        "**One margin formula, `services/margin.py`**",
        [
            "app/inventory/services/margin.py",
            "app/inventory/services/stock_grid.py",
            "app/inventory/public.py",
            "app/sales/services/deal_margin.py",
            "tests/inventory/test_kan1265_cost_basis_margin.py",
            "tests/inventory/test_kan1322_stock_margin_column.py",
            "app/inventory/services/stock_history.py",
            "app/inventory/schemas/stock_history.py",
            "app/inventory/services/reconciliation_targets.py",
        ],
    ),
    (
        "inventory-money.md",
        "**Prices** (Anto, KAN-920): the server refuses only a price at or below zero",
        [
            "app/inventory/services/stock_item.py",
            "app/inventory/services/pricing.py",
            "app/inventory/schemas/stock_item.py",
            "frontend/apps/dms/src/modules/stock/pricePlausibility.ts",
            "frontend/apps/dms/src/modules/stock/components/stock-detail/usePriceConfirmation.tsx",
        ],
    ),
    (
        "inventory-money.md",
        "**Landed cost is Wagenbuch lines**",
        [
            "app/inventory/services/ledger.py",
            "app/inventory/services/purchase.py",
            "tests/inventory/test_kan920_purchase_price_and_landed_cost.py",
            "alembic/versions/inventory/04ab4cc24646_kan_513_one_configuration_one_stock_item.py",
        ],
    ),
    (
        "vehicle-plates.md",
        "«current» is the **Swiss** day",
        [
            "app/vehicle/services/plate.py",
            "app/vehicle/models/plate.py",
            "app/vehicle/public.py",
            "tests/vehicle/test_vehicle_plate_recording.py",
            "tests/plate_support.py",
        ],
    ),
    (
        "vehicle-plates.md",
        "Plates are not restricted: no per-user limit",
        [
            "app/vehicle/services/plate.py",
            "app/vehicle/api/vehicle_mdm.py",
            "app/vehicle/api/lookup.py",
            "app/vehicle/schemas/lookup.py",
            "app/aftersales/services/car_names.py",
            "tests/architecture/test_plate_lookup_is_not_enumerable.py",
            "tests/architecture/test_shared_identity_lookup_response_shape.py",
            "tests/vehicle/test_vehicle_lookup.py",
            "tests/vehicle/test_kan461_vehicle_grid.py",
            "tests/vehicle/test_vehicle_mdm_search_identifier.py",
        ],
    ),
    (
        "vehicle-plates.md",
        "A plate is stored in one spelling (`normalise_kontrollschild`)",
        ["app/core/validators.py", "app/vehicle/services/plate.py", "tests/vehicle/test_vehicle_merge.py"],
    ),
    (
        "inventory-money.md",
        "**Fiktiver Vorsteuerabzug** (Art. 28a MWSTG) is recorded at purchase booking",
        [
            "app/inventory/services/purchase.py",
            "app/inventory/services/stock_item_audit.py",
            "app/inventory/services/stock_history.py",
            "tests/inventory/test_inventory_group_listing.py",
        ],
    ),
    (
        "vehicle-plates.md",
        "recorded from `sales.contract.plate_recorded` (`services/sale_plate.py`, KAN-1379)",
        ["app/vehicle/consumers.py", "app/vehicle/models/sale_plate.py", "tests/sales/test_sales_invoice_plate_handover.py"],
    ),
    # KAN-1908: contact.md was nearly full (11,905 of 12,000 bytes on main, 02.01.2027).
    (
        "contact-channels.md",
        "**exactly one primary per type-group**",
        [
            "app/contact/services/contact_channels.py",
            "app/contact/services/contact_common.py",
            "app/contact/services/contact_merge.py",
            "tests/contact/test_contact.py",
            "frontend/apps/dms/src/modules/contact/components/ContactCreateFlow.tsx",
            "app/contact/services/addresses.py",
            "app/contact/models/contact.py",
            "app/contact/api/contacts.py",
            "tests/contact/test_contact_channels.py",
        ],
    ),
    (
        "contact-channels.md",
        "A create elects its row when the group has no **usable** primary",
        ["app/contact/services/contact_channels.py", "app/contact/services/contact_common.py", "tests/contact/test_contact_channels.py"],
    ),
    (
        "contact-channels.md",
        "**Changing a row's type settles both type-groups**",
        ["app/contact/services/contact_channels.py", "tests/contact/test_contact_channels.py"],
    ),
    (
        "contact-channels.md",
        "**A contact keeps at least one usable phone or email** (FR-03)",
        ["app/contact/services/contact_channels.py", "app/contact/services/contact_common.py", "tests/contact/test_contact.py"],
    ),
    (
        "contact-channels.md",
        "are **read-model projections, never stored**",
        [
            "app/contact/services/projections.py",
            "app/contact/models/contact.py",
            "app/contact/services/message_recipient.py",
            "app/contact/services/invoice_address.py",
            "app/contact/public.py",
            "app/contact/services/contact_grid.py",
            "app/contact/services/contact_search.py",
            "tests/contact/test_kan1582_primary_of_type.py",
            "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactChannelsSummary.tsx",
        ],
    ),
    (
        "contact-channels.md",
        "`consentScope` (marketing / invoicing / service",
        [
            "app/contact/schemas/contact.py",
            "app/contact/services/contact_channels.py",
            "tests/contact/test_consent_scope.py",
            "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactPointsEditor.tsx",
            "frontend/apps/dms/src/modules/contact/contactOptions.ts",
            "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactDetailContent.tsx",
            "frontend/apps/dms/src/modules/contact/components/contact-detail/OverviewTab.tsx",
        ],
    ),
]


def _rule(name: str) -> rule_budget.Rule:
    text = (RULES / name).read_text(encoding="utf-8")
    return rule_budget.Rule(name, len(text.encode()), rule_budget.frontmatter_globs(text))


@pytest.mark.parametrize(("name", "sentence", "governed"), MOVED)
def test_a_moved_ruling_loads_on_the_files_it_governs(name: str, sentence: str, governed: list[str]) -> None:
    rule = _rule(name)
    missing = [path for path in governed if not rule.loads_for(path)]
    assert missing == [], f"{name} does not load on {missing}"


@pytest.mark.parametrize(("name", "sentence", "governed"), MOVED)
def test_a_moved_ruling_lives_in_exactly_one_rule_file(name: str, sentence: str, governed: list[str]) -> None:
    holders = [p.name for p in sorted(RULES.glob("*.md")) if sentence in p.read_text(encoding="utf-8")]
    assert holders == [name]


def test_the_offer_workspace_ticket_no_longer_loads_the_moved_files() -> None:
    tree = rule_budget.Tree(None)
    _, loaded = rule_budget.scenario_totals(tree)["full-stack sales ticket"]
    moved = {
        "valuation-trade-in-contract.md", "ui-i18n-kit.md", "ui-i18n-address.md", "sales-contract-screens.md",
        "migrations-models.md", "migrations-seeds.md", "ui-i18n-endonyms.md", "vehicle-configurator-paid-extras.md",
        "ui-grid-toolbar.md", "sales-contracts.md", "tests-architecture.md", "sales-owner.md", "sales-list.md",
        "ui-number-fields.md",
    }
    assert moved.isdisjoint(Path(rule.name).name for rule in loaded)


@pytest.mark.parametrize("governed", sorted({path for _, _, paths in MOVED for path in paths}))
def test_a_governed_file_exists(governed: str) -> None:
    """A renamed file would otherwise keep matching a glob by its old name."""

    assert (Path(rule_budget.ROOT) / governed).is_file()


def _passages(name: str) -> list[str]:
    """The file's bullets and paragraphs as a session sees them: the maintainer note is stripped."""

    text = re.sub(r"<!--.*?-->", "", (RULES / name).read_text(encoding="utf-8"), flags=re.DOTALL)
    return re.split(r"\n(?=- |#)|\n\s*\n", text)


@pytest.mark.parametrize(("source", "topic", "moved_to"), [
    ("migrations.md", "**An index, an enum column or a lock**", "migrations-models.md"),
    ("migrations.md", "**Rows a migration inserts are literals**", "migrations-seeds.md"),
    ("ui-i18n.md", "the four language endonyms", "ui-i18n-endonyms.md"),
    ("vehicle-configurator-hosts.md", "`ConfigurationPaidExtras`", "vehicle-configurator-paid-extras.md"),
    ("ui-grid.md", "**The toolbar line**", "ui-grid-toolbar.md"),
    ("ui-shell.md", "**Global search (⌘K)", "ui-shell-search.md"),
    ("sales.md", "The contract's own lifecycle", "sales-contracts.md"),
    ("sales.md", "`owner_user_id` + label on offer, contract and deal; `created_by`", "sales-owner.md"),
    ("sales-screens.md", "**The responsible seller** (`DealOwnerSelect`, «Übernehmen»)", "sales-owner.md"),
    ("sales-screens.md", "**The Sales list** (tabs, search)", "sales-list.md"),
    ("sales-screens.md", "What the five pricing inputs hold back", "ui-number-fields.md"),
    ("tests.md", "append_only_support.past_the_refusal", "tests-architecture.md"),
    ("inventory.md", "**Money on the car**", "inventory-money.md"),
    ("vehicle-mdm.md", "## The Kontrollschild register", "vehicle-plates.md"),
    ("contact.md", "Phones, e-mails and addresses as child rows", "contact-channels.md"),
])
def test_the_file_a_ruling_left_names_its_new_home(source: str, topic: str, moved_to: str) -> None:
    """In the passage the ruling left, not somewhere else in the file."""

    [passage] = [p for p in _passages(source) if topic in p]
    assert f"`{moved_to}`" in passage
