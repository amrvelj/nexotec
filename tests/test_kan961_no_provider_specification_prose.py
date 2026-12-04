"""KAN-961 — the repository is public for now (Anto, 2026-11-13): a provider's
interface specification is cited by field name, code and section number,
never quoted in its own prose. This guard fails on the German sentences that
were quoted from the AutoScout24 specification outside the adapter and its
tests (`app/inventory/models/stock_item.py`'s `exterior_colour` comment, and
the dealer-note comment on `stock_item_publishing`). KAN-925 paraphrases the
adapter's own quotes; add any quote found later to `_QUOTED` with its fix.
Migrations already on `main` are immutable and only cite sections, so they
are not searched.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_QUOTED = (
    "Grundfarbe muss im String vorhanden sein",
    "nur für den Betrieb sichtbar",
)


def test_no_specification_sentence_is_quoted_in_app_or_tests():
    me = Path(__file__).resolve()
    found = []
    for folder in ("app", "tests"):
        for path in (ROOT / folder).rglob("*.py"):
            if path.resolve() == me:
                continue
            text = path.read_text(encoding="utf-8")
            found.extend(f"{path.relative_to(ROOT)}: «{quote}»" for quote in _QUOTED if quote in text)
    assert found == []
