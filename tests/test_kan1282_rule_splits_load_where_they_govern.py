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
    assert {"valuation-trade-in-contract.md", "ui-i18n-kit.md", "ui-i18n-address.md"}.isdisjoint(
        Path(rule.name).name for rule in loaded
    )
