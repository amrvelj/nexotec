"""The SPA has a sentence for every refusal reason and blocking field the API names (KAN-679).

`frontend/apps/dms/src/shared/apiRefusal.test.ts` scans `app/` for the literal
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
API_REFUSAL_TS = DMS_SRC / "shared" / "apiRefusal.ts"
# Spread into REASON_KEYS, split from it for the file size.
WORKTIME_REFUSALS_TS = DMS_SRC / "shared" / "apiRefusalWorktime.ts"
NOT_A_REFUSAL_JSON = DMS_SRC / "shared" / "notARefusalReasons.json"
# KAN-1265 PR 2: the field list moved out of BlockingConditionBanner.tsx; the banner and the car
# page's open points both read it here.
BLOCKING_FIELDS_TS = DMS_SRC / "modules" / "stock" / "components" / "stock-detail" / "blockingConditionText.ts"
# KAN-1320: every module of the inventory context that builds a listing check or a blocking
# condition, not only listing_conditions.py (listing_identity.py and website_listing.py build theirs
# positionally). apiRefusal.test.ts walks the same folder with the same pattern.
INVENTORY_APP = APP / "inventory"
# A `Check(` or `BlockingCondition(` call and its first argument: `field="…"` or a positional literal
# (group 2), else whatever stands there (group 3); `ListingCheck(` too (its field labels a chip). `class Check(`
# is not a call. A constructor bound to another name (`_CHECK_ALIAS`) cannot be read, so it fails the scan.
_CHECK_CALL = re.compile(
    r'(?<![\w])(?<!class )(?:BlockingCondition|ListingCheck|Check)(?:\.model_(?:validate|construct))?\(\s*(?:field\s*=\s*)?(?:"([^"]*)"|([^\s,)][^,)]*))'
)
_CHECK_ALIAS = re.compile(
    r'(?:\bimport\b[^\n]*\b(?:BlockingCondition|ListingCheck|Check)\s+as\b|=\s*(?:BlockingCondition|ListingCheck|Check)\s*$)',
    re.MULTILINE,
)
# The one non-literal first argument allowed: Check.as_blocking() re-states its own field.
_DERIVED_FIELD = "self.field"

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
    assert "...WORKTIME_REFUSAL_REASONS," in table.group(1)
    entries = table.group(1) + WORKTIME_REFUSALS_TS.read_text(encoding="utf-8")
    named = re.findall(r"^\s*([a-z0-9_]+):|^\s*'([a-z0-9_]+)',?$", entries, re.MULTILINE)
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
        "a refusal reason the SPA cannot say: add it to REASON_KEYS in frontend/apps/dms/src/shared/apiRefusal.ts "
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


def listing_check_fields(root: Path = INVENTORY_APP) -> tuple[list[str], list[str]]:
    """KAN-1320: the field of every listing check or blocking condition built under `root`,
    whatever the call style, and every call whose field is not a literal (`path:line: text`),
    which the scans cannot read and so refuse."""

    named: list[str] = []
    unreadable: list[str] = []
    for path in sorted(root.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for match in _CHECK_CALL.finditer(source):
            literal, other = match.group(1), match.group(2)
            if literal is not None:
                named.append(literal)
            elif other is not None and other.strip() != _DERIVED_FIELD:
                line = source.count("\n", 0, match.start()) + 1
                unreadable.append(f"{path.relative_to(root)}:{line}: {match.group(0).strip()}")
        for match in _CHECK_ALIAS.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            unreadable.append(f"{path.relative_to(root)}:{line}: alias {match.group(0).strip()}")
    return named, unreadable


def unlabelled_fields(named: list[str]) -> list[str]:
    """Each field the SPA lacks: in BLOCKING_FIELDS, its sentence and its chip label, per language."""

    banner = BLOCKING_FIELDS_TS.read_text(encoding="utf-8")
    known = re.search(r"const BLOCKING_FIELDS = new Set\(\[([^\]]*)\]\)", banner)
    assert known, "blockingConditionText.ts no longer declares BLOCKING_FIELDS as this test reads it"
    missing = [f"BLOCKING_FIELDS: {field}" for field in named if f"'{field}'" not in known.group(1)]
    for language, bundle in read_bundles(DEFAULT_BUNDLES_DIR).items():
        detail = bundle.get("stockDetail", {})
        sentences = detail.get("publishing", {}).get("blockingCondition", {})
        labels = detail.get("openPoints", {}).get("notPublished", {}).get("field", {})
        missing += [f"{language.value} sentence: {field}" for field in named if not isinstance(sentences.get(field), str)]
        missing += [f"{language.value} chip label: {field}" for field in named if not isinstance(labels.get(field), str)]
    return sorted(set(missing))


def test_the_check_scan_reads_every_call_style_in_every_inventory_module():
    """KAN-1320: the marketplace's identity checks (listing_identity.py) and the website's own
    (website_listing.py) are built positionally in other files; the scan reads them all."""

    named, unreadable = listing_check_fields()
    assert unreadable == []
    for field in ("Bilder", "InvSetzJahr", "Energieetikette", "Marke", "Typ", "VehicleType", "Lagerstatus", "publishingProfile"):
        assert field in named


def test_a_positional_check_without_a_label_fails_the_scan(tmp_path):
    """KAN-1320, proved red: a new module building `Check("…", …)` positionally, or `field=` with a
    name the SPA does not know, is reported; a field held in a variable cannot be read and fails."""

    module = tmp_path / "services" / "new_channel.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        'checks = [Check("Kan1320Positional", "x", met=False), BlockingCondition(field="Kan1320Keyword", message="y")]\n'
        "other = Check(field_name, 'z', met=True)\n"
        'qualified = listing_conditions.Check("Kan1320Qualified", "q", met=False)\n'
        "built = BlockingCondition.model_validate(payload)\n"
        'chip = ListingCheck(field="Kan1320Chip", met=True)\n'
        "C = Check\n"
        "class Check(BaseModel):\n    pass\n"
        "return BlockingCondition(field=self.field, message=self.message)\n",
        encoding="utf-8",
    )
    named, unreadable = listing_check_fields(tmp_path)
    assert named == ["Kan1320Positional", "Kan1320Keyword", "Kan1320Qualified", "Kan1320Chip"]
    assert unreadable == [
        "services/new_channel.py:2: Check(field_name",
        "services/new_channel.py:4: BlockingCondition.model_validate(payload",
        "services/new_channel.py:6: alias = Check",
    ]
    missing = unlabelled_fields(named)
    assert "BLOCKING_FIELDS: Kan1320Positional" in missing
    assert "de chip label: Kan1320Keyword" in missing


def test_the_blocking_condition_banner_knows_every_field_the_api_names():
    # KAN-1265 PR 5: each condition is a `Check(…)`, its blocking condition derived from it; KAN-1320:
    # in every inventory module that builds one, keyword or positional. KAN-1265 PR 2: the car page's
    # open points name each field on a chip, in the board's words.
    named, unreadable = listing_check_fields()
    assert named
    assert unreadable == [], "a listing check whose field the scan cannot read: name it with a literal"
    assert unlabelled_fields(named) == [], "a listing field without its entry, sentence or chip label"
