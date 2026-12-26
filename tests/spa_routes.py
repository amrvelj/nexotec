"""The addresses the SPA serves, read from `App.tsx`: what a link the backend hands out may
name. A nested `<Route>` adds its path to its parent's, as React Router does; an address that
only redirects is not served (`MovedAddress`, `SettingsAreaAddress`)."""

import re
from pathlib import Path

DMS = Path(__file__).resolve().parents[1] / "frontend" / "apps" / "dms" / "src"

_ATTRIBUTE = r'(?:index|caseSensitive|path=(?:"[^"]*"|\{\w+\})|element=\{<.*?/>\})'
_TAG = re.compile(rf"<Route((?:\s+{_ATTRIBUTE})*)\s*(/?)>|</Route>", re.DOTALL)
_REDIRECTS = {"MovedAddress", "SettingsAreaAddress"}


def app_source() -> str:
    return (DMS / "App.tsx").read_text(encoding="utf-8")


def served_addresses(source: str | None = None) -> dict[str, str]:
    """Each address a screen is served at, with the component that serves it."""

    text = source if source is not None else app_source()
    parents: list[str] = []
    served: dict[str, str] = {}
    for tag in _TAG.finditer(text):
        if tag.group(0) == "</Route>":
            parents.pop()
            continue
        attributes = tag.group(1)
        path = re.search(r'path="([^"]*)"', attributes)
        base = parents[-1] if parents else ""
        own = path.group(1) if path else ""
        address = own if own.startswith("/") else f"{base}/{own}".rstrip("/") if own else base
        if not tag.group(2):
            parents.append(address)
            continue
        element = re.search(r"element=\{<(\w+)", attributes)
        # A path given by a constant (`path={STATUS_PATH}`) is not read: no link is checked against it.
        if element and element.group(1) not in _REDIRECTS and "path={" not in attributes:
            served[address] = element.group(1)
    assert parents == [], "every <Route> in App.tsx is closed"
    return served
