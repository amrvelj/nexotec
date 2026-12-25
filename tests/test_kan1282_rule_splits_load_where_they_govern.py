"""KAN-1282 / KAN-1279: rule passages moved out of the full-stack sales scenario by audience.

Each moved ruling must still load on the files it governs (`rule_budget.Rule.loads_for`, as Claude Code
reads the `paths` globs), exist in exactly one rule file, and stay out of the files an offer-workspace
ticket reads.
"""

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
            "frontend/apps/dms/src/hooks/useDataGridLabels.ts",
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
    assert {"valuation-trade-in-contract.md", "ui-i18n-kit.md", "ui-i18n-address.md", "sales-contract-screens.md"}.isdisjoint(
        Path(rule.name).name for rule in loaded
    )
