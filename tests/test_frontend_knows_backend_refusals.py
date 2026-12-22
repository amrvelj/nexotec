"""The SPA has a sentence for every refusal reason and blocking field the API names (KAN-679).

`frontend/apps/dms/src/utils/apiRefusal.test.ts` scans `app/` for the literal
refusal reasons and the marketplace blocking fields, and fails on one the SPA
cannot say. `scripts/dev/check` picks its lanes from the diff, and the
frontend lane runs only for a `frontend/` change: a backend-only PR that adds
a reason never ran that scan, merged green, and left `main` red (PR #316).
These are the same two scans in the backend lane, so the change that breaks
the rule is the one that fails. The vitest file keeps its own copy for the
frontend-side change (a sentence or a table entry removed).

The SPA's facts are read as files, never by running node: the reasons not
said on screen from `notARefusalReasons.json` (both tests read it), the
reasons the table knows from `REASON_KEYS`' source (the vitest file pins that
reading to `TRANSLATED_REFUSAL_REASONS`), the banner's fields from
`BLOCKING_FIELDS`, and the sentences from the four locale bundles.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.import_ui_translation_bundles import DEFAULT_BUNDLES_DIR, read_bundles

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
DMS_SRC = ROOT / "frontend" / "apps" / "dms" / "src"
API_REFUSAL_TS = DMS_SRC / "utils" / "apiRefusal.ts"
NOT_A_REFUSAL_JSON = DMS_SRC / "utils" / "notARefusalReasons.json"
# KAN-1265 PR 2: the field list moved out of BlockingConditionBanner.tsx; the banner and the car
# page's open points both read it here.
BLOCKING_FIELDS_TS = DMS_SRC / "modules" / "stock" / "components" / "stock-detail" / "blockingConditionText.ts"
LISTING_CONDITIONS = APP / "inventory" / "services" / "listing_conditions.py"

# The three literal forms apiRefusal.test.ts reads, verbatim (its REASON_LITERALS; a vitest case pins the two lists).
_REASON_LITERALS = (
    re.compile(r'"reason":\s*"([a-z0-9_]+)"'),
    re.compile(r'^(?:REFUSAL_REASON|COLLEAGUE_CANNOT_ACT_THERE)\s*=\s*"([a-z0-9_]+)"', re.MULTILINE),
    re.compile(r'reason: str = "([a-z0-9_]+)"'),
)


# KAN-796: a reason raised through a named constant (`"reason": RECIPIENT_REFUSED`) is
# resolved against the module-level string constants: the raising module's own, else
# every module's of that name (an imported constant). apiRefusal.test.ts reads with the
# same two patterns (its REASON_CONSTANT_* pair; a vitest case pins them).
_REASON_CONSTANT_USE = re.compile(r'"reason":\s*([A-Z][A-Z0-9_]*)(?![\w.])')
_REASON_CONSTANT_DEFINITION = re.compile(r'^([A-Z][A-Z0-9_]*)(?::[^=\n]*)?\s*=\s*"([a-z0-9_]+)"', re.MULTILINE)


def raised_reasons(app_root: Path = APP) -> set[str]:
    """Every reason a module under `app_root` raises (or logs): the literal
    ones, and the ones named by a module-level string constant."""

    raised: set[str] = set()
    sources = {path: path.read_text(encoding="utf-8") for path in sorted(app_root.rglob("*.py"))}
    everywhere: dict[str, set[str]] = {}
    for source in sources.values():
        for name, value in _REASON_CONSTANT_DEFINITION.findall(source):
            everywhere.setdefault(name, set()).add(value)
    for path, source in sources.items():
        for pattern in _REASON_LITERALS:
            raised.update(pattern.findall(source))
        own = dict(_REASON_CONSTANT_DEFINITION.findall(source))
        for name in _REASON_CONSTANT_USE.findall(source):
            values = {own[name]} if name in own else everywhere.get(name, set())
            assert values, f"{path}: the reason constant {name} names no module-level string this scan can read"
            raised.update(values)
    return raised


def translated_reasons() -> set[str]:
    """The reasons `REASON_KEYS` names: its `reason: 'key'` entries and its
    `'reason',` list items — the reading apiRefusal.test.ts pins."""

    source = API_REFUSAL_TS.read_text(encoding="utf-8")
    table = re.search(r"^const REASON_KEYS: Record<string, string> = \{\n(.*?)^\}\n", source, re.MULTILINE | re.DOTALL)
    assert table, "apiRefusal.ts no longer declares REASON_KEYS as this test reads it"
    named = re.findall(r"^\s*([a-z0-9_]+):|^\s*'([a-z0-9_]+)',?$", table.group(1), re.MULTILINE)
    return {key or item for key, item in named}


def not_a_refusal() -> set[str]:
    return set(json.loads(NOT_A_REFUSAL_JSON.read_text(encoding="utf-8")))


def untranslated(raised: set[str], translated: set[str], exempt: set[str]) -> list[str]:
    return sorted(raised - translated - exempt)


def test_the_scan_reads_the_backend_and_the_table():
    raised = raised_reasons()
    translated = translated_reasons()
    for reason in ("no_signed_contract", "contract_not_pending", "last_manager"):
        assert reason in raised
        assert reason in translated


def test_every_listed_non_refusal_is_still_raised():
    raised = raised_reasons()
    assert sorted(not_a_refusal() - raised) == [], "no longer raised — drop it from notARefusalReasons.json"


def test_the_spa_translates_every_literal_reason_the_api_raises():
    assert untranslated(raised_reasons(), translated_reasons(), not_a_refusal()) == [], (
        "a refusal reason the SPA cannot say: add it to REASON_KEYS in frontend/apps/dms/src/utils/apiRefusal.ts "
        "with its sentence in all four bundles, or — if it is never a refusal body, or a refusal no SPA request can "
        "reach — to notARefusalReasons.json"
    )


def test_a_new_untranslated_reason_under_app_alone_fails(tmp_path):
    """The reproduction of KAN-679: a backend-only change raising a reason the SPA lacks."""

    module = tmp_path / "inventory" / "services" / "new_rule.py"
    module.parent.mkdir(parents=True)
    module.write_text('raise ConflictError("x", details={"reason": "kan_679_probe"})\n', encoding="utf-8")
    raised = raised_reasons() | raised_reasons(tmp_path)
    assert untranslated(raised, translated_reasons(), not_a_refusal()) == ["kan_679_probe"]


def test_a_reason_raised_through_a_named_constant_is_read(tmp_path):
    """KAN-796: the send route raised seven reasons through constants, and the
    scan read only literals — so none of them had to be translated."""

    module = tmp_path / "sales" / "services" / "new_rule.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        'KAN_796_PROBE = "kan_796_probe"\nIMPORTED: Final = "kan_796_imported"\n'
        'raise ConflictError("x", details={"reason": KAN_796_PROBE})\n',
        encoding="utf-8",
    )
    user = tmp_path / "integration" / "services" / "user.py"
    user.parent.mkdir(parents=True)
    user.write_text('raise ConflictError("x", details={"reason": IMPORTED, "other": Model.reason})\n', encoding="utf-8")
    assert raised_reasons(tmp_path) == {"kan_796_probe", "kan_796_imported"}
    assert untranslated(raised_reasons() | raised_reasons(tmp_path), translated_reasons(), not_a_refusal()) == [
        "kan_796_imported",
        "kan_796_probe",
    ]


def test_the_send_routes_constant_named_reasons_are_read():
    raised = raised_reasons()
    for reason in ("recipient_refused", "whatsapp_template_not_approved", "document_has_no_contact"):
        assert reason in raised


def test_the_blocking_condition_banner_knows_every_field_the_api_names():
    # KAN-1265 PR 5: each condition is a `Check(field=…)`, its blocking condition derived from it.
    named = re.findall(r'(?:BlockingCondition|Check)\(\s*field="([^"]+)"', LISTING_CONDITIONS.read_text(encoding="utf-8"))
    assert named
    banner = BLOCKING_FIELDS_TS.read_text(encoding="utf-8")
    known = re.search(r"const BLOCKING_FIELDS = new Set\(\[([^\]]*)\]\)", banner)
    assert known, "blockingConditionText.ts no longer declares BLOCKING_FIELDS as this test reads it"
    assert [field for field in named if f"'{field}'" not in known.group(1)] == [], "a field BLOCKING_FIELDS lacks"
    missing = []
    for language, bundle in read_bundles(DEFAULT_BUNDLES_DIR).items():
        sentences = bundle.get("stockDetail", {}).get("publishing", {}).get("blockingCondition", {})
        missing += [f"{language.value}: {field}" for field in named if not isinstance(sentences.get(field), str)]
    assert missing == [], "a blocking field without its sentence in stockDetail.publishing.blockingCondition"
    # KAN-1265 PR 2: the car page's open points name each field on a chip, in the board's words.
    unlabelled = []
    for language, bundle in read_bundles(DEFAULT_BUNDLES_DIR).items():
        labels = bundle.get("stockDetail", {}).get("openPoints", {}).get("notPublished", {}).get("field", {})
        unlabelled += [f"{language.value}: {field}" for field in named if not isinstance(labels.get(field), str)]
    assert unlabelled == [], "a blocking field without its chip label in stockDetail.openPoints.notPublished.field"
