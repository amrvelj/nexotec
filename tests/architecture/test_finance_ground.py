"""The ground of Finance (FIN1-01 PR 1, KAN-1183; ADR-288 (1); checks 193 and 195 of Finance
build slice 1).

- 193: nothing reaches past `app.finance.public` (import-linter's forbidden contract), Finance's
  inside is its four layers, each importing only the ones below (the `layers` contract), and
  neither contract carries an exception. That the contracts pass is `lint-imports`' (CI,
  `scripts/dev/check`); that no context below Finance imports it, `test_context_dependency_direction`.
- 195: no table of Finance has a foreign key into another context (CLAUDE.md rule 2). Vacuous
  until Finance's first table; it holds from that table on.
"""

import tomllib
from pathlib import Path

import sqlalchemy as sa

from app import model_registry  # noqa: F401 — every mapped class registered
from app.db import Base

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FINANCE = _REPO_ROOT / "app" / "finance"
_LAYERS = ["api", "processes", "engine", "ledger"]  # top first, as import-linter reads them
_OTHER_CONTEXTS = {
    "platform", "worktime", "planning", "contact", "vehicle", "sales", "inventory", "valuation", "integration",
    "aftersales", "parts", "reporting", "compliance",
}


def _contracts() -> dict[str, dict]:
    with (_REPO_ROOT / "pyproject.toml").open("rb") as f:
        return {c["name"]: c for c in tomllib.load(f)["tool"]["importlinter"]["contracts"]}


def test_finance_has_a_door_contract_and_four_inner_layers():
    contracts = _contracts()

    door = contracts["Only app.finance.public is reachable from outside finance"]
    assert door["type"] == "forbidden"
    assert set(door["forbidden_modules"]) == {f"app.finance.{layer}" for layer in _LAYERS}
    assert set(door["source_modules"]) == {f"app.{context}" for context in _OTHER_CONTEXTS}

    layers = contracts["Finance's four inner layers (ADR-288)"]
    assert layers["type"] == "layers"
    assert layers["containers"] == ["app.finance"]
    assert layers["layers"] == _LAYERS
    assert layers["exhaustive"] is True and layers["exhaustive_ignores"] == ["public"]
    for contract in (door, layers):
        assert "ignore_imports" not in contract and "unmatched_ignore_imports_alerting" not in contract

    inside = {p.name for p in _FINANCE.iterdir() if p.name != "__pycache__" and p.name != "__init__.py"}
    assert inside == {*_LAYERS, "public.py"}


def foreign_keys_out_of(tables: set[sa.Table]) -> list[str]:
    names = {table.name for table in tables}
    return sorted(
        f"{table.name}.{fk.parent.name} -> {fk.column.table.name}"
        for table in tables
        for fk in table.foreign_keys
        if fk.column.table.name not in names
    )


def _finance_tables() -> set[sa.Table]:
    return {
        mapper.local_table
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("app.finance.") and isinstance(mapper.local_table, sa.Table)
    }


def test_no_finance_table_has_a_foreign_key_into_another_context():
    assert foreign_keys_out_of(_finance_tables()) == []


def test_the_guard_sees_a_foreign_key_into_another_context():
    metadata = sa.MetaData()
    other = sa.Table("contact", metadata, sa.Column("id", sa.Integer, primary_key=True))
    account = sa.Table("finance_account", metadata, sa.Column("id", sa.Integer, primary_key=True))
    line = sa.Table(
        "finance_journal_line", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.ForeignKey(account.c.id)),
        sa.Column("contact_id", sa.ForeignKey(other.c.id)),
    )
    assert foreign_keys_out_of({account, line}) == ["finance_journal_line.contact_id -> contact"]
