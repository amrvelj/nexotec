"""KAN-616: the UI-string bundles live as `locales/<language>/<namespace>.json`.

The split script moves a one-file-per-language bundle into namespace files (a namespace above the
size cap split by its second level) and writes the typed `locales/<language>.ts` that assembles
them; the comparison script reads either layout. These tests run both on a throwaway folder; the
real bundles' parity, cap and index are `localeKeyParity.test.ts`'s.
"""

import json

import pytest

from scripts import compare_locale_bundles, import_ui_translation_bundles, split_locale_bundles

BUNDLE = {
    "common": {"retry": "Erneut", "nested": {"a": "A"}},
    "apiRefusal": {"notFound": "Nicht gefunden", "reasons": {"vin": "FIN", "km": "Kilometer"}, "forms": {"x": "y"}},
}


def _parts(folder, core, parts):
    (folder / "textParts.json").write_text(json.dumps({"core": core, "parts": parts}), encoding="utf-8")


@pytest.fixture
def locales(tmp_path, monkeypatch):
    # As in the app: src/i18n/locales/ beside src/i18n/textParts.json (KAN-992).
    folder = tmp_path / "locales"
    folder.mkdir()
    for language in split_locale_bundles.LANGUAGES:
        (folder / f"{language}.json").write_text(split_locale_bundles.dump(BUNDLE), encoding="utf-8")
    _parts(tmp_path, ["common"], {})
    # Small enough that apiRefusal (and only it) is split by its second level.
    size = len(split_locale_bundles.dump(BUNDLE["apiRefusal"]).encode())
    monkeypatch.setattr(split_locale_bundles, "MAX_FILE_BYTES", size - 1)
    return folder


def test_split_writes_one_file_per_namespace_and_splits_an_oversized_one(locales):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])

    assert not list(locales.glob("*.json"))
    assert sorted(p.name for p in (locales / "de").iterdir()) == [
        "apiRefusal.forms.json", "apiRefusal.json", "apiRefusal.reasons.json", "common.json",
    ]
    assert json.loads((locales / "de" / "apiRefusal.json").read_text()) == {"notFound": "Nicht gefunden"}
    index = (locales / "de.ts").read_text()
    assert "import ns_apiRefusal__reasons from './de/apiRefusal.reasons.json'" in index
    assert "apiRefusal: { ...ns_apiRefusal, forms: ns_apiRefusal__forms, reasons: ns_apiRefusal__reasons }," in index
    assert "  common: ns_common," in index


def test_every_reader_assembles_the_split_files_back_into_the_same_bundle(locales):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])

    names = [str(p.relative_to(locales)) for p in locales.rglob("*.json")]
    assembled = compare_locale_bundles.assemble("fr", names, lambda n: (locales / n).read_text(encoding="utf-8"))
    assert assembled == BUNDLE
    assert import_ui_translation_bundles.read_bundle(locales / "fr") == BUNDLE


def test_split_leaves_a_language_that_already_has_its_folder_alone(locales, capsys):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])

    assert "de/ exists - left alone" in capsys.readouterr().out


def test_the_real_bundles_read_the_same_through_the_import_script_and_the_comparison(tmp_path):
    """The import script and the comparison each carry a reader; on the shipped files they agree."""

    root = split_locale_bundles.LOCALES_DIR
    names = [str(p.relative_to(root)) for p in root.rglob("*.json")]
    for language in split_locale_bundles.LANGUAGES:
        via_compare = compare_locale_bundles.assemble(language, names, lambda n: (root / n).read_text(encoding="utf-8"))
        assert import_ui_translation_bundles.read_bundle(root / language) == via_compare
        assert len(compare_locale_bundles.flatten(via_compare)) > 1000


# --- KAN-786: a child too large for one file is cut into shards by hand -------------


def _shard(locales, language, name, content):
    (locales / language / name).write_text(split_locale_bundles.dump(content), encoding="utf-8")


def test_the_shards_of_one_child_assemble_back_into_it_in_every_reader(locales):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    for language in split_locale_bundles.LANGUAGES:
        (locales / language / "apiRefusal.reasons.json").unlink()
        _shard(locales, language, "apiRefusal.reasons.vehicle.json", {"vin": "FIN"})
        _shard(locales, language, "apiRefusal.reasons.common.json", {"km": "Kilometer"})
    split_locale_bundles.main(["index", "--locales-dir", str(locales)])

    index = (locales / "de.ts").read_text()
    assert "import ns_apiRefusal__reasons__vehicle from './de/apiRefusal.reasons.vehicle.json'" in index
    assert (
        "reasons: { ...ns_apiRefusal__reasons__common, ...ns_apiRefusal__reasons__vehicle }" in index
    ), index
    names = [str(p.relative_to(locales)) for p in locales.rglob("*.json")]
    assembled = compare_locale_bundles.assemble("fr", names, lambda n: (locales / n).read_text(encoding="utf-8"))
    assert assembled == BUNDLE
    assert import_ui_translation_bundles.read_bundle(locales / "fr") == BUNDLE


def test_index_refuses_a_key_in_two_shards(locales):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    (locales / "de" / "apiRefusal.reasons.json").unlink()
    _shard(locales, "de", "apiRefusal.reasons.vehicle.json", {"vin": "FIN", "km": "km"})
    _shard(locales, "de", "apiRefusal.reasons.common.json", {"km": "Kilometer"})

    with pytest.raises(SystemExit, match="'km' is in both"):
        split_locale_bundles.main(["index", "--locales-dir", str(locales)])


def test_index_refuses_a_fifth_level(locales):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    _shard(locales, "de", "apiRefusal.reasons.vehicle.more.json", {"x": "y"})

    with pytest.raises(SystemExit, match="at most <namespace>.<key>.<shard>.json"):
        split_locale_bundles.main(["index", "--locales-dir", str(locales)])


def test_index_refuses_a_child_with_both_a_whole_file_and_shards(locales):
    """The readers would disagree on it: a spread merges both, the scripts' sorted reads let the
    whole file replace the shards before it (KAN-786 review)."""

    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    _shard(locales, "de", "apiRefusal.reasons.common.json", {"other": "Anderes"})

    with pytest.raises(SystemExit, match="both a whole file and shards"):
        split_locale_bundles.main(["index", "--locales-dir", str(locales)])


# KAN-992 (ADR-293): the app fetches a language in parts.


def test_index_writes_one_file_per_language_and_part_and_the_two_files_the_app_fetches_them_by(locales):
    _parts(locales.parent, ["common"], {"refusals": ["apiRefusal"]})
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])

    core = (locales / "fr.core.ts").read_text()
    assert "import ns_common from './fr/common.json'" in core and "apiRefusal" not in core
    refusals = (locales / "fr.refusals.ts").read_text()
    assert "apiRefusal: { ...ns_apiRefusal, forms: ns_apiRefusal__forms, reasons: ns_apiRefusal__reasons }," in refusals
    assert "common" not in refusals
    assert "apiRefusal" in (locales / "fr.ts").read_text()  # the whole bundle stays, for tests and types
    assert "export type TextPart = 'core' | 'refusals'" in (locales.parent / "textParts.ts").read_text()
    loaders = (locales.parent / "bundleLoaders.ts").read_text()
    assert "      refusals: () => import('./locales/it.refusals')," in loaders
    assert "    apiRefusal: 'refusals'," in loaders and "    common: 'core'," in loaders


def test_a_namespace_listed_nowhere_goes_to_the_part_other(locales):
    _parts(locales.parent, ["common"], {})
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])

    assert "apiRefusal" in (locales / "de.other.ts").read_text()
    assert "export type TextPart = 'core' | 'other'" in (locales.parent / "textParts.ts").read_text()


def test_index_removes_the_file_of_a_part_that_is_gone(locales):
    _parts(locales.parent, ["common"], {"refusals": ["apiRefusal"]})
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    _parts(locales.parent, ["common", "apiRefusal"], {})
    split_locale_bundles.main(["index", "--locales-dir", str(locales)])

    assert not list(locales.glob("*.refusals.ts"))
    assert "apiRefusal" in (locales / "en.core.ts").read_text()


@pytest.mark.parametrize(
    ("core", "parts", "refusal"),
    [
        (["common"], {"a": ["common"]}, "is in both 'core' and 'a'"),
        (["common", "gone"], {}, "'gone' has no locale file"),
        (["common"], {"other": ["apiRefusal"]}, "the part name 'other' is reserved"),
        (["common"], {"core": ["apiRefusal"]}, "the part name 'core' is reserved"),
        (["common"], {"two-words": ["apiRefusal"]}, "'two-words' is not a plain identifier"),
    ],
)
def test_index_refuses_a_parts_file_that_does_not_hold(locales, core, parts, refusal):
    split_locale_bundles.main(["split", "--locales-dir", str(locales)])
    _parts(locales.parent, core, parts)
    with pytest.raises(SystemExit, match=refusal):
        split_locale_bundles.main(["index", "--locales-dir", str(locales)])
