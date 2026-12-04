"""KAN-961 — the repository is public for now (Anto, 2026-11-13): a provider's
interface specification is cited by field name, code and section number, never
quoted in its own prose. This guard reads every quoted string (between "…" or
«…», 12 characters or more) in `app/` and `tests/` and fails on one whose
SHA-256 is a sentence known to come from the AutoScout24 specification. The
sentences are named by hash only, as `test_no_real_provider_account_values.py`
names account values, so the guard does not republish them. Add a hash when a
quote is found and reworded; KAN-925 (PR #473) rewords the adapter's own quotes
and adds theirs once it has merged. Migrations already on `main` are immutable
and only cite sections; they are not searched.
"""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A lookahead at every opening quote, so a short quoted word before a sentence on the same line
# cannot pair with its opening quote and hide it.
_QUOTED = re.compile(r'(?=["«]([^"«»\n]{12,240})["»])')

# sha256 of each known sentence, stripped of surrounding spaces and trailing punctuation.
_SPECIFICATION_SENTENCES = frozenset(
    {
        "3bf535ceb149fc3c53160b2f75f8c84f4ac8752503e415fdde74e7ff3041700f",
        "89a2db58091f2210871811b4a714fe4fba319f3be4af191aa36273bcb8f06c9d",
    }
)


def _digest(text: str) -> str:
    return hashlib.sha256(text.strip().rstrip(",.;:").strip().encode("utf-8")).hexdigest()


def test_no_specification_sentence_is_quoted_in_app_or_tests():
    found = []
    for folder in ("app", "tests"):
        for path in (ROOT / folder).rglob("*.py"):
            for match in _QUOTED.finditer(path.read_text(encoding="utf-8")):
                if _digest(match.group(1)) in _SPECIFICATION_SENTENCES:
                    found.append(f"{path.relative_to(ROOT)}: a quoted specification sentence at offset {match.start()}")
    assert found == []
