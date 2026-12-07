"""The SPA's UI-string bundles, one file per namespace and language (KAN-616).

Layout: `frontend/apps/dms/src/i18n/locales/<language>/<namespace>.json` holds one top-level
namespace of the bundle (`apiRefusal`, `contactDetail`, ...). A namespace larger than
`MAX_FILE_BYTES` is split by its second level: `<namespace>.<key>.json` holds that one child
object and `<namespace>.json` keeps the rest. `locales/<language>.ts` is generated: it imports
every file of the language (typed, as JSON modules) and assembles the bundle i18next is given,
so `import('./locales/de')` stays one chunk per language (KAN-438) and a test reading
`de.apiRefusal.notFound` keeps its types.

    python3 scripts/split_locale_bundles.py split   # <language>.json -> <language>/<namespace>.json
    python3 scripts/split_locale_bundles.py index   # rewrite every <language>.ts from the files present

A child that is itself too large is cut into **shards** by hand (KAN-786):
`<namespace>.<key>.<shard>.json` holds part of that child's keys, and every shard of one child is
merged back into it (`apiRefusal.reasons.<area>.json` -> `apiRefusal.reasons`, the area being the
context that raises the reason, `common` for one raised in more than one). A key sits in exactly
one shard, the same shard in every language; `index` refuses a key in two shards.

**Parts** (KAN-992, ADR-305): `src/i18n/textParts.json` sorts the namespaces into `core`, fetched
before the first paint, and named parts that a screen fetches when it opens; a namespace listed
nowhere goes to the part `other`. `index` writes, per language, `locales/<language>.<part>.ts`
(the namespaces of that part) besides `locales/<language>.ts` (the whole bundle, which tests and
types read and the app never fetches), and the two files the app fetches them by:
`src/i18n/textParts.ts` (the part names, a type) and `src/i18n/bundleLoaders.ts` (one fetch per
language and part, and which part holds each namespace).

`split` is the one-time move (KAN-616); it is idempotent - a language that already has its folder
is left alone. Run `index` after adding or removing a namespace file; `localeKeyParity.test.ts`
fails while a `<language>.ts` misses a file or a language misses a namespace another one has.
"""

import argparse
import json
import sys
from collections.abc import Collection, Sequence
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parents[1] / "frontend" / "apps" / "dms" / "src" / "i18n" / "locales"
CORE_PART = "core"
OTHER_PART = "other"
LANGUAGES = ("de", "fr", "it", "en")
# KAN-616 exit criterion 1: no locale file above 25 KB. localeKeyParity.test.ts holds the same number.
MAX_FILE_BYTES = 25_000


def dump(value: object) -> str:
    """The bundles' on-disk form: two-space indent, UTF-8 as is, a final newline."""
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def namespace_files(namespace: str, value: object) -> dict[str, object]:
    """File name -> content for one namespace: one file, or split by its second level when too big."""
    if len(dump(value).encode("utf-8")) <= MAX_FILE_BYTES or not isinstance(value, dict):
        return {f"{namespace}.json": value}
    files: dict[str, object] = {}
    rest = {key: child for key, child in value.items() if not isinstance(child, dict)}
    for key, child in value.items():
        if isinstance(child, dict):
            if "." in key:
                raise SystemExit(f"KAN-616 split: {namespace}.{key} has a dot in its key; split it by hand.")
            files[f"{namespace}.{key}.json"] = child
    if rest:
        files[f"{namespace}.json"] = rest
    for name, content in files.items():
        if len(dump(content).encode("utf-8")) > MAX_FILE_BYTES:
            raise SystemExit(f"KAN-616 split: {name} is still above {MAX_FILE_BYTES} bytes; split it by hand.")
    return files


def split(locales_dir: Path) -> None:
    for language in LANGUAGES:
        legacy = locales_dir / f"{language}.json"
        folder = locales_dir / language
        if folder.is_dir():
            print(f"{language}: {folder.name}/ exists - left alone")
            continue
        bundle = json.loads(legacy.read_text(encoding="utf-8"))
        folder.mkdir()
        written = 0
        for namespace, value in bundle.items():
            for name, content in namespace_files(namespace, value).items():
                (folder / name).write_text(dump(content), encoding="utf-8")
                written += 1
        legacy.unlink()
        print(f"{language}: {len(bundle)} namespaces -> {written} files in {folder.name}/")


def _identifier(name: str) -> str:
    return "ns_" + name.removesuffix(".json").replace(".", "__")


def index_source(folder: Path, only: Collection[str] | None = None, part: str | None = None) -> str:
    """`<language>.ts` (every namespace), or with `only`, `<language>.<part>.ts` (those namespaces)."""
    names = sorted(path.name for path in folder.glob("*.json") if only is None or path.name.split(".")[0] in only)
    imports = "\n".join(f"import {_identifier(name)} from './{folder.name}/{name}'" for name in names)
    # namespace -> (its own file or None, {second-level key -> [its files: whole, or its shards]})
    namespaces: dict[str, tuple[str | None, dict[str, list[str]]]] = {}
    for name in names:
        parts = name.removesuffix(".json").split(".")
        own, subs = namespaces.get(parts[0], (None, {}))
        if len(parts) == 1:
            own = name
        elif len(parts) in (2, 3):
            subs.setdefault(parts[1], []).append(name)
        else:
            raise SystemExit(f"KAN-786 index: {folder.name}/{name} - at most <namespace>.<key>.<shard>.json")
        namespaces[parts[0]] = (own, subs)
    entries = []
    for namespace, (own, subs) in namespaces.items():
        if not subs:
            entries.append(f"  {namespace}: {_identifier(namespace)},")
            continue
        members = [f"...{_identifier(namespace)}"] if own else []
        for sub, files in subs.items():
            if len(files) == 1 and files[0].count(".") == 2:
                members.append(f"{sub}: {_identifier(files[0])}")
                continue
            if any(name.count(".") == 2 for name in files):
                raise SystemExit(
                    f"KAN-786 index: {folder.name}/{namespace}.{sub} has both a whole file and shards - "
                    "the readers would disagree; keep one"
                )
            _refuse_a_key_in_two_shards(folder, files)
            members.append(f"{sub}: {{ {', '.join(f'...{_identifier(name)}' for name in files)} }}")
        entries.append(f"  {namespace}: {{ {', '.join(members)} }},")
    what = (
        f"// The texts of the part `{part}` (KAN-992, src/i18n/textParts.json), fetched as one file.\n"
        if part is not None
        else "// The whole bundle: tests and types read it, the app fetches its parts (KAN-992).\n"
    )
    return (
        f"// Generated by scripts/split_locale_bundles.py (KAN-616) - do not edit by hand. Strings live in\n"
        f"// ./{folder.name}/<namespace>.json; after adding or removing one of those files, run\n"
        f"// `python3 scripts/split_locale_bundles.py index`.\n"
        f"{what}"
        f"{imports}\n\n"
        f"const bundle = {{\n" + "\n".join(entries) + "\n}\n\nexport default bundle\n"
    )


def _refuse_a_key_in_two_shards(folder: Path, files: list[str]) -> None:
    """A spread lets the later shard win silently: a key in two shards is refused instead (KAN-786)."""
    seen: dict[str, str] = {}
    for name in files:
        content = json.loads((folder / name).read_text(encoding="utf-8"))
        if not isinstance(content, dict):
            raise SystemExit(f"KAN-786 index: {folder.name}/{name} - a shard holds an object")
        for key in content:
            if key in seen:
                raise SystemExit(f"KAN-786 index: {folder.name}: {key!r} is in both {seen[key]} and {name}")
            seen[key] = name


def text_parts(parts_file: Path, namespaces: Collection[str]) -> dict[str, str]:
    """Namespace -> its part, from textParts.json; a namespace listed nowhere goes to `other`.

    Refused: a namespace in two lists, a name no language file has, a part called `core` or
    `other` under "parts", and a part name that is not a plain identifier (it becomes a file name
    and a key in TypeScript)."""
    config = json.loads(parts_file.read_text(encoding="utf-8"))
    lists = {CORE_PART: config[CORE_PART], **config["parts"]}
    part_of: dict[str, str] = {}
    for part, members in lists.items():
        if part == OTHER_PART or (part == CORE_PART and members is not config[CORE_PART]):
            raise SystemExit(f"KAN-992 index: {parts_file.name}: the part name {part!r} is reserved")
        if not part.isidentifier() or not part.isascii():
            raise SystemExit(f"KAN-992 index: {parts_file.name}: {part!r} is not a plain identifier")
        for namespace in members:
            if namespace in part_of:
                raise SystemExit(
                    f"KAN-992 index: {parts_file.name}: {namespace!r} is in both {part_of[namespace]!r} and {part!r}"
                )
            if namespace not in namespaces:
                raise SystemExit(f"KAN-992 index: {parts_file.name}: {namespace!r} has no locale file")
            part_of[namespace] = part
    for namespace in namespaces:
        part_of.setdefault(namespace, OTHER_PART)
    return part_of


def part_names(part_of: dict[str, str], parts_file: Path) -> list[str]:
    """`core` first, then the parts in textParts.json's order, then `other` when it holds anything."""
    listed = list(json.loads(parts_file.read_text(encoding="utf-8"))["parts"])
    used = set(part_of.values())
    return [CORE_PART, *(part for part in listed if part in used), *([OTHER_PART] if OTHER_PART in used else [])]


def text_parts_source(parts: Sequence[str]) -> str:
    union = " | ".join(f"'{part}'" for part in parts)
    return (
        "// Generated by scripts/split_locale_bundles.py (KAN-992) - do not edit by hand. The parts are\n"
        "// set in ./textParts.json; after a change there, run `python3 scripts/split_locale_bundles.py index`.\n\n"
        "/** A group of namespaces fetched as one file per language (ADR-305). `core` is fetched before the\n"
        " * first paint; a screen names the others it needs in App.tsx (`lazyPage`). */\n"
        f"export type TextPart = {union}\n"
    )


def bundle_loaders_source(parts: Sequence[str], part_of: dict[str, str]) -> str:
    loaders = "\n".join(
        f"    {language}: {{\n"
        + "".join(f"      {part}: () => import('./locales/{language}.{part}'),\n" for part in parts)
        + "    },"
        for language in LANGUAGES
    )
    table = "\n".join(f"    {namespace}: '{part_of[namespace]}'," for namespace in sorted(part_of))
    return (
        "// Generated by scripts/split_locale_bundles.py (KAN-992) - do not edit by hand. The parts are\n"
        "// set in ./textParts.json; after a change there, run `python3 scripts/split_locale_bundles.py index`.\n"
        "import type { TextSource } from './index'\n\n"
        "/** How the texts are fetched: one file per language and part, none of them start-up code\n"
        " * (KAN-438, ADR-293, ADR-305), and which part holds each namespace. Imported by the entry alone (main.tsx,\n"
        " * which hands it to `fetchTextsWith`) and by tests, never by a screen or by `i18n/index.ts`: this\n"
        " * module names the files by their hashed names, so the file that holds it is renamed with every\n"
        " * changed text. In the entry that costs nothing more (chunk-groups.test.ts holds that only the\n"
        " * entry names them); anywhere else it renamed 121 of 186 files. */\n"
        "export const onDemandTexts: TextSource = {\n"
        f"  loaders: {{\n{loaders}\n  }},\n"
        f"  partOf: {{\n{table}\n  }},\n"
        "}\n"
    )


def _write(target: Path, source: str) -> None:
    if not target.is_file() or target.read_text(encoding="utf-8") != source:
        target.write_text(source, encoding="utf-8")
        print(f"wrote {target.name}")
    else:
        print(f"{target.name} up to date")


def index(locales_dir: Path) -> None:
    parts_file = locales_dir.parent / "textParts.json"
    namespaces = sorted({path.name.split(".")[0] for path in (locales_dir / LANGUAGES[0]).glob("*.json")})
    part_of = text_parts(parts_file, namespaces)
    parts = part_names(part_of, parts_file)
    for language in LANGUAGES:
        folder = locales_dir / language
        _write(locales_dir / f"{language}.ts", index_source(folder))
        for part in parts:
            members = {namespace for namespace, owner in part_of.items() if owner == part}
            _write(locales_dir / f"{language}.{part}.ts", index_source(folder, members, part))
        for stale in locales_dir.glob(f"{language}.*.ts"):
            if stale.name.split(".")[1] not in parts:
                stale.unlink()
                print(f"removed {stale.name}")
    _write(locales_dir.parent / "textParts.ts", text_parts_source(parts))
    _write(locales_dir.parent / "bundleLoaders.ts", bundle_loaders_source(parts, part_of))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("split", "index"))
    parser.add_argument("--locales-dir", type=Path, default=LOCALES_DIR)
    args = parser.parse_args(argv)
    if args.command == "split":
        split(args.locales_dir)
    index(args.locales_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
