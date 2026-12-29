"""KAN-1662: `frontend/package-lock.json` keeps the `libc` entry of each native package built for glibc or
musl. npm decides by it which of a package's Linux builds to install; npm 10 (Node 22, a cloud session's
machine) drops the entries without a word whenever it writes the lock file, and npm 11 (Node 24, the one
`.node-version` names, CI and the image) writes them. `frontend/package.json` names npm 11 as its
`packageManager`. Reading the lock with npm 10 (`npm ci`) is harmless; writing it with npm 10 is what
this test catches.

A native build is recognised by its name: a Linux package whose name ends in `-gnu` or `-musl` (the
`…-gnueabihf` / `…-musleabihf` arm builds declare no `libc` upstream, so npm writes none for them). A
build named otherwise is not seen here."""

from __future__ import annotations

import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_FRONTEND = _ROOT / "frontend"
_NATIVE = re.compile(r"(?:^|/)[^/]*linux[^/]*-(gnu|musl)$")
_LIBC = {"gnu": "glibc", "musl": "musl"}
REWRITE = (
    "write the lock file again with npm 11: `npx -y npm@11 install --package-lock-only` in frontend/ "
    "(npm 10, Node 22, drops these entries)"
)


def missing_libc(lock: dict) -> list[str]:
    """The native glibc or musl packages of `lock` whose `libc` entry is missing or wrong."""

    missing = []
    for key, entry in lock.get("packages", {}).items():
        name = key.rsplit("node_modules/", 1)[-1]
        found = _NATIVE.search(name)
        if found and entry.get("libc") != [_LIBC[found.group(1)]]:
            missing.append(name)
    return missing


def _lock() -> dict:
    return json.loads((_FRONTEND / "package-lock.json").read_text())


def test_every_native_glibc_or_musl_package_keeps_its_libc_entry():
    lock = _lock()
    natives = [key for key in lock["packages"] if _NATIVE.search(key.rsplit("node_modules/", 1)[-1])]
    assert len(natives) >= 10  # not vacuous: oxlint, rolldown and lightningcss ship such builds
    assert missing_libc(lock) == [], REWRITE


def test_the_workspace_names_npm_11():
    manager = json.loads((_FRONTEND / "package.json").read_text()).get("packageManager", "")
    assert re.fullmatch(r"npm@11\.\d+\.\d+", manager), f"frontend/package.json names {manager!r}, not npm 11"


def test_an_entry_npm_10_dropped_is_found():
    # Red before green: the shape npm 10 writes.
    lock = {
        "packages": {
            "node_modules/@scope/binding-linux-x64-gnu": {"version": "1.0.0", "os": ["linux"], "libc": ["glibc"]},
            "node_modules/@scope/binding-linux-x64-musl": {"version": "1.0.0", "os": ["linux"]},
            "node_modules/tool-linux-arm64-gnu": {"version": "1.0.0", "os": ["linux"], "libc": ["musl"]},
            "node_modules/tool-linux-arm-gnueabihf": {"version": "1.0.0", "os": ["linux"]},
            "node_modules/tool-darwin-arm64": {"version": "1.0.0", "os": ["darwin"]},
        }
    }
    assert missing_libc(lock) == ["@scope/binding-linux-x64-musl", "tool-linux-arm64-gnu"]
