"""Setting declarations (KAN-805, ADR-214): what an area may store in the
settings store, declared in code by the area that reads it.

A-RULE-0: a module reads configuration and never owns it. So an area above
platform (Aftersales, Parts, Planning …) does not keep a settings table of
its own: it declares each setting here — its key, its kind, what «not set»
does, whether it is a setup-checklist item — and platform stores the values
(`setting_store`). The declarations are registered at start-up by the
composition root `app/setting_registry.py`, which names each area's
registration, so platform imports no area (ADR-131) and nothing registers by
an import's side effect (the message-type registry's pattern, KAN-217).

**Nothing commercial is shipped as a value** (D-A-06): a declaration may say
what «not set» *acts as* for a switch, a number or a choice (O18 «hours»), never
for an amount or a text. «Not set» is a state of its own, not a default value:
the reader is told the setting is not set, and what it acts as.

Keys are strings, `<area>.<name>`; `tests/architecture/test_setting_keys_declared_and_read.py`
fails on a key read and not declared, and on a key declared and read by nobody.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from decimal import Decimal

from app.core.permissions import ModuleCode
from app.platform.organisation.services.decimal_places import decimal_places

KEY_MAX_LENGTH = 64
TEXT_MAX_LENGTH = 500
TEXT_LANGUAGES = ("de", "fr", "it", "en")
# The tests' own area (tests/setting_store_support.py); refused unless a test opens it.
TEST_AREA = "testarea"
_test_area_open = False

# setting_value.value_decimal is Numeric(18, 4): fourteen digits before the point.
_NUMERIC_LIMIT = Decimal("1E14")
_KEY = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
_CHOICE = re.compile(r"[a-z][a-z0-9_]*")


class SettingKind(enum.StrEnum):
    SWITCH = "switch"
    NUMBER = "number"
    # A sum of money in CHF, to the Rappen.
    AMOUNT = "amount"
    # One of the declared codes; each code's label is a translation key.
    CHOICE = "choice"
    # A text with one name and a translation per language (ruling 176).
    TEXT = "text"


class WhenNotSet(enum.StrEnum):
    """What «not set» does — said per setting, read by the reader."""

    # Nothing happens: the reader goes on without it (O17: «the proposal is exact»).
    QUIET = "quiet"
    # The reader refuses what needs it, and says which setting is missing (O16).
    REFUSES = "refuses"
    # The reader behaves as if `acts_as` were set (O18: «hours»). Never commercial (D-A-06).
    ACTS_AS = "acts_as"


class SettingDeclarationError(ValueError):
    """A declaration that would make the store wrong — raised at start-up."""


@dataclass(frozen=True)
class SettingDeclaration:
    key: str
    # The entitlement module the area belongs to (`aftersales`, `parts` …);
    # None: every Betrieb has it.
    module: str | None
    kind: SettingKind
    when_not_set: WhenNotSet
    acts_as: bool | Decimal | str | None = None
    # Number and amount bounds; a number's decimals (an amount has two).
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    decimals: int = 0
    # A whole number that must divide this one without remainder (KAN-808, O6: the
    # planner's grid is a divisor of 60, so every hour starts on it — Anto, 2026-11-25).
    divides: Decimal | None = None
    # The unit a number is shown in (`minutes`, `per_hour` …), a translation key's last part.
    unit: str | None = None
    choices: tuple[str, ...] = ()
    # An item of the Betrieb's setup checklist, open while the setting is not set
    # (KAN-805 PR-3); `checklist_blocks` names the action it blocks, None: it only
    # notifies (Anto, 2026-11-24).
    checklist_item: bool = False
    checklist_blocks: str | None = None
    # A rule across two keys (KAN-806, check 49): choosing the choice needs the
    # other setting in force wherever the choice is, and that setting cannot be
    # cleared while the choice stands (`setting_rules`). Pairs (choice, key), so
    # the declaration stays hashable. O18 «work_units» needs O19.
    choice_requires: tuple[tuple[str, str], ...] = ()
    # A rule across two numbers (KAN-808; Anto, 2026-11-25): this setting's value is a
    # whole multiple of the named setting's wherever both are in force, and neither may be
    # written to break it (`setting_rules`). O7, the slot length, is a multiple of O6, the grid.
    multiple_of: str | None = None

    @property
    def area(self) -> str:
        return self.key.split(".", 1)[0]


def _check(declaration: SettingDeclaration) -> None:
    key = declaration.key
    if not _KEY.fullmatch(key) or len(key) > KEY_MAX_LENGTH:
        raise SettingDeclarationError(
            f"Setting key {key!r} is not `<area>.<name>` in lower case, at most {KEY_MAX_LENGTH} characters."
        )
    if declaration.module is not None and declaration.module not in {code.value for code in ModuleCode}:
        raise SettingDeclarationError(f"Setting {key!r} names {declaration.module!r}, no module of Nexotec.")
    if key.startswith(TEST_AREA + ".") and not _test_area_open:
        raise SettingDeclarationError(f"Setting {key!r}: the area {TEST_AREA!r} is the tests' own.")
    kind = SettingKind(declaration.kind)
    if kind == SettingKind.CHOICE:
        if not declaration.choices or len(set(declaration.choices)) != len(declaration.choices):
            raise SettingDeclarationError(f"Setting {key!r} is a choice without distinct choices.")
        bad = [code for code in declaration.choices if not _CHOICE.fullmatch(code) or len(code) > KEY_MAX_LENGTH]
        if bad:
            raise SettingDeclarationError(f"Setting {key!r}: choice codes {bad} are not lower-case identifiers.")
    elif declaration.choices:
        raise SettingDeclarationError(f"Setting {key!r} is not a choice but declares choices.")
    if kind not in (SettingKind.NUMBER, SettingKind.AMOUNT) and (
        declaration.minimum is not None or declaration.maximum is not None
    ):
        raise SettingDeclarationError(f"Setting {key!r}: only a number or an amount has bounds.")
    if declaration.minimum is not None and declaration.maximum is not None and declaration.minimum > declaration.maximum:
        raise SettingDeclarationError(f"Setting {key!r}: its minimum is above its maximum.")
    if kind == SettingKind.NUMBER and not 0 <= declaration.decimals <= 4:
        raise SettingDeclarationError(f"Setting {key!r}: a number has 0 to 4 decimals.")
    if kind != SettingKind.NUMBER and declaration.decimals:
        raise SettingDeclarationError(f"Setting {key!r}: only a number declares its decimals.")
    if declaration.divides is not None:
        divides = declaration.divides
        if kind != SettingKind.NUMBER or declaration.decimals:
            raise SettingDeclarationError(f"Setting {key!r}: only a whole number divides another.")
        if not divides.is_finite() or divides <= 0 or divides != divides.to_integral_value():
            raise SettingDeclarationError(f"Setting {key!r}: what it divides is a whole number above zero.")
        if declaration.minimum is None or declaration.minimum <= 0:
            raise SettingDeclarationError(f"Setting {key!r}: a divisor needs a minimum above zero.")
    if declaration.checklist_blocks is not None and not declaration.checklist_item:
        raise SettingDeclarationError(f"Setting {key!r} blocks an action but is no checklist item.")
    if declaration.multiple_of is not None:
        other = declaration.multiple_of
        if kind != SettingKind.NUMBER or declaration.decimals:
            raise SettingDeclarationError(f"Setting {key!r}: only a whole number is a multiple of another.")
        if other == key or not _KEY.fullmatch(other):
            raise SettingDeclarationError(f"Setting {key!r} is a multiple of {other!r}, no other key.")
        # KAN-840: the rule counts set values only («not set» breaks nothing), so a
        # number whose «not set» acts as a value takes no part in it.
        if WhenNotSet(declaration.when_not_set) == WhenNotSet.ACTS_AS:
            raise SettingDeclarationError(f"Setting {key!r} acts as a value when not set, so it is no multiple of another.")
    for choice, required in declaration.choice_requires:
        if kind != SettingKind.CHOICE or choice not in declaration.choices:
            raise SettingDeclarationError(f"Setting {key!r}: {choice!r} is no choice of it, so it requires nothing.")
        if required == key or not _KEY.fullmatch(required):
            raise SettingDeclarationError(f"Setting {key!r}: its choice {choice!r} requires {required!r}, no other key.")

    when = WhenNotSet(declaration.when_not_set)
    if when != WhenNotSet.ACTS_AS:
        if declaration.acts_as is not None:
            raise SettingDeclarationError(f"Setting {key!r} names what «not set» acts as, but does not act as it.")
        return
    if kind in (SettingKind.AMOUNT, SettingKind.TEXT):
        raise SettingDeclarationError(
            f"Setting {key!r}: an amount or a text never acts as a shipped value when not set (D-A-06)."
        )
    try:
        validate_value(declaration, declaration.acts_as)
    except SettingValueError as exc:
        raise SettingDeclarationError(f"Setting {key!r}: what «not set» acts as is no valid value: {exc}") from exc


class SettingValueError(ValueError):
    """A value that does not fit its declaration; `reason` is the refusal code,
    `details` what the refusal names besides (the other key of a cross-key rule)."""

    def __init__(self, message: str, *, reason: str, details: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.details = details or {}


@dataclass(frozen=True)
class TextValue:
    """A text setting's value: one name, and a translation per language where
    one is given (ruling 176). Without one, the name is shown as typed."""

    name: str
    translations: tuple[tuple[str, str], ...] = ()

    def in_language(self, language: str) -> str:
        return dict(self.translations).get(language, self.name)


def validate_value(declaration: SettingDeclaration, value: object) -> bool | Decimal | str | TextValue:
    """The value, checked against the declaration; refused with a reason code."""

    kind = SettingKind(declaration.kind)
    key = declaration.key
    if kind == SettingKind.SWITCH:
        if not isinstance(value, bool):
            raise SettingValueError(f"{key} takes on or off.", reason="setting_value_not_a_switch")
        return value
    if kind in (SettingKind.NUMBER, SettingKind.AMOUNT):
        if isinstance(value, bool) or not isinstance(value, Decimal) or not value.is_finite():
            raise SettingValueError(f"{key} takes a number.", reason="setting_value_not_a_number")
        # The size first: it compares without arithmetic, so a huge exponent never overflows below.
        if value.copy_abs() >= _NUMERIC_LIMIT:  # copy_abs is exact; abs() rounds and can overflow
            raise SettingValueError(f"{key} is less than {_NUMERIC_LIMIT} in size.", reason="setting_value_too_large")
        places = 2 if kind == SettingKind.AMOUNT else declaration.decimals
        if decimal_places(value) > places:
            raise SettingValueError(f"{key} takes at most {places} decimals.", reason="setting_value_too_many_decimals")
        if declaration.minimum is not None and value < declaration.minimum:
            raise SettingValueError(f"{key} is at least {declaration.minimum}.", reason="setting_value_below_minimum")
        if declaration.maximum is not None and value > declaration.maximum:
            raise SettingValueError(f"{key} is at most {declaration.maximum}.", reason="setting_value_above_maximum")
        if declaration.divides is not None and declaration.divides % value != 0:
            # The minimum above zero (`_check`) keeps the division defined.
            raise SettingValueError(
                f"{key} divides {declaration.divides} without remainder.",
                reason="setting_value_not_a_divisor",
                details={"divides": str(declaration.divides)},
            )
        return value
    if kind == SettingKind.CHOICE:
        if value not in declaration.choices:
            raise SettingValueError(f"{key} takes one of {list(declaration.choices)}.", reason="setting_value_not_a_choice")
        assert isinstance(value, str)
        return value
    if not isinstance(value, TextValue):
        raise SettingValueError(f"{key} takes a text.", reason="setting_value_not_a_text")
    name = value.name.strip()
    if not name or len(name) > TEXT_MAX_LENGTH:
        raise SettingValueError(
            f"{key} takes a name of 1 to {TEXT_MAX_LENGTH} characters.", reason="setting_value_text_length"
        )
    translations = []
    for language, text in sorted(dict(value.translations).items()):
        if language not in TEXT_LANGUAGES:
            raise SettingValueError(f"{key}: {language!r} is no language of Nexotec.", reason="setting_value_language")
        text = text.strip()
        if len(text) > TEXT_MAX_LENGTH:
            raise SettingValueError(f"{key}: a translation is at most {TEXT_MAX_LENGTH} characters.", reason="setting_value_text_length")
        if text:
            translations.append((language, text))
    return TextValue(name=name, translations=tuple(translations))


_REGISTRY: dict[str, SettingDeclaration] = {}


def register_setting(declaration: SettingDeclaration) -> None:
    """Adds a declaration; the composition root calls it for each area at
    start-up. The same declaration again is a no-op; another one under the
    same key is refused."""

    _check(declaration)
    existing = _REGISTRY.get(declaration.key)
    if existing is not None:
        if existing == declaration:
            return
        raise SettingDeclarationError(f"Setting {declaration.key!r} is already declared otherwise.")
    _REGISTRY[declaration.key] = declaration


def check_declaration_references() -> None:
    """Start-up check, after every area registered: a key a choice requires is
    declared, belongs to the same module (or to none), and is no text; a key a
    number is a multiple of is declared, of the same module (or none), and a
    whole number above zero. Raised at start-up so a rule never names a key
    nobody can set."""

    for declaration in _REGISTRY.values():
        for choice, required in declaration.choice_requires:
            other = _REGISTRY.get(required)
            if other is None:
                raise SettingDeclarationError(
                    f"Setting {declaration.key!r}: its choice {choice!r} requires {required!r}, which nobody declared."
                )
            if other.module not in (None, declaration.module):
                raise SettingDeclarationError(
                    f"Setting {declaration.key!r} requires {required!r} of another module ({other.module!r})."
                )
            if SettingKind(other.kind) == SettingKind.TEXT:
                raise SettingDeclarationError(f"Setting {declaration.key!r} requires the text {required!r}.")
        if declaration.multiple_of is not None:
            other = _REGISTRY.get(declaration.multiple_of)
            if other is None:
                raise SettingDeclarationError(
                    f"Setting {declaration.key!r} is a multiple of {declaration.multiple_of!r}, which nobody declared."
                )
            if other.module not in (None, declaration.module):
                raise SettingDeclarationError(
                    f"Setting {declaration.key!r} is a multiple of {other.key!r} of another module ({other.module!r})."
                )
            if SettingKind(other.kind) != SettingKind.NUMBER or other.decimals or other.minimum is None or other.minimum <= 0:
                raise SettingDeclarationError(
                    f"Setting {declaration.key!r} is a multiple of {other.key!r}, which is no whole number above zero."
                )
            if WhenNotSet(other.when_not_set) == WhenNotSet.ACTS_AS:  # KAN-840
                raise SettingDeclarationError(
                    f"Setting {declaration.key!r} is a multiple of {other.key!r}, which acts as a value when not set."
                )


def declared_settings_in_write_order() -> tuple[SettingDeclaration, ...]:
    """Every declaration, a key that a choice requires before the choice
    (KAN-806), and a key a number is a multiple of before the number (KAN-808:
    O6 before O7): a writer of several settings at once — the copy from a
    sister Betrieb — then never meets `setting_choice_requires_setting` for a
    pair it brings whole. Otherwise by key."""

    ordered: list[SettingDeclaration] = []
    seen: set[str] = set()

    def visit(declaration: SettingDeclaration) -> None:
        if declaration.key in seen:
            return
        seen.add(declaration.key)
        for _, required in declaration.choice_requires:
            other = _REGISTRY.get(required)
            if other is not None:
                visit(other)
        if declaration.multiple_of is not None:
            divisor = _REGISTRY.get(declaration.multiple_of)
            if divisor is not None:
                visit(divisor)
        ordered.append(declaration)

    for declaration in declared_settings():
        visit(declaration)
    return tuple(ordered)


def multiple_rules() -> tuple[tuple[SettingDeclaration, str], ...]:
    """Every rule across two numbers: (the multiple's declaration, the key it is a multiple of)."""

    return tuple(
        (declaration, declaration.multiple_of)
        for declaration in declared_settings()
        if declaration.multiple_of is not None
    )


def choice_rules() -> tuple[tuple[SettingDeclaration, str, str], ...]:
    """Every cross-key rule: (the choice's declaration, the choice, the key it requires)."""

    return tuple(
        (declaration, choice, required)
        for declaration in declared_settings()
        for choice, required in declaration.choice_requires
    )


def unregister_setting(key: str) -> None:
    """Tests only: removes a sample declaration again."""

    _REGISTRY.pop(key, None)


def open_test_area(is_open: bool) -> None:
    """Tests only: lets `testarea.*` samples be declared."""

    global _test_area_open
    _test_area_open = is_open


def declared_settings() -> tuple[SettingDeclaration, ...]:
    """Every declaration, ordered by key."""

    return tuple(_REGISTRY[key] for key in sorted(_REGISTRY))


def get_declaration(key: str) -> SettingDeclaration | None:
    return _REGISTRY.get(key)
