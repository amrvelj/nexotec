"""KAN-1134: one Node major, stated once in `.node-version` at the root. Render's version detection
reads that file (render.com/docs/node-version; that it does so for this `runtime: python` service is
to be confirmed by the next staging deploy log, and a dashboard `NODE_VERSION` would outrank it); CI's `setup-node` steps take it as `node-version-file`; the Dockerfile's
frontend stage cannot read a file in `FROM`, so this test holds its image tag to it. A second
statement anywhere — a `node-version:` literal, a `NODE_VERSION` in render.yaml, an `engines` field
or an `.nvmrc` — fails here."""

from __future__ import annotations

import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_WORKFLOWS = sorted((_ROOT / ".github" / "workflows").glob("*.yml"))


def _major() -> str:
    text = (_ROOT / ".node-version").read_text().strip()
    assert re.fullmatch(r"\d+", text), f".node-version states a major only, got {text!r}"
    return text


def _setup_node_steps(workflow: str) -> list[str]:
    """Each `actions/setup-node` step's `with:` block, as text."""

    return re.findall(r"uses: actions/setup-node@[^\n]*\n((?:[ \t]+[^\n]*\n)*?)(?=[ \t]*- |\Z)", workflow)


def test_every_setup_node_step_reads_the_file():
    steps = {path.name: _setup_node_steps(path.read_text()) for path in _WORKFLOWS}
    assert sum(len(found) for found in steps.values()) >= 2  # not vacuous: test.yml's two frontend jobs
    for name, found in steps.items():
        for step in found:
            assert "node-version-file: .node-version" in step, f"{name}: a setup-node step states its own version"
    for path in _WORKFLOWS:
        assert not re.search(r"^\s*node-version:", path.read_text(), re.MULTILINE), f"{path.name} states a Node version"


def test_the_dockerfile_builds_the_spa_on_the_same_major():
    (tag,) = re.findall(r"^FROM node:([^\s]+)", (_ROOT / "Dockerfile").read_text(), re.MULTILINE)
    assert tag.split("-")[0].split(".")[0] == _major()


def test_nothing_else_states_a_node_version():
    assert not (_ROOT / ".nvmrc").exists()
    assert "NODE_VERSION" not in (_ROOT / "render.yaml").read_text()
    workspace = [_ROOT / "frontend" / "package.json", *(_ROOT / "frontend" / "apps").glob("*/package.json"),
                 *(_ROOT / "frontend" / "packages").glob("*/package.json")]
    assert len(workspace) >= 3
    for manifest in workspace:
        assert "node" not in json.loads(manifest.read_text()).get("engines", {}), manifest


def test_the_step_reader_sees_a_literal_version():
    # Red before green: a planted step with its own version is found.
    planted = (
        "    steps:\n"
        "      - uses: actions/setup-node@v4\n"
        "        with:\n"
        '          node-version: "22"\n'
        "      - name: npm ci\n"
    )
    (step,) = _setup_node_steps(planted)
    assert "node-version-file" not in step and 'node-version: "22"' in step
