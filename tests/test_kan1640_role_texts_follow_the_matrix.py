"""KAN-1640: the Users screen says beside each role what it may change (`usersAdmin.accessRoleSummary`).
The text stays true to what the API enforces: `accessRoleWrites.json` names, per role, the matrix rows
its text puts in words, and this test holds that list to `CAPABILITY_MATRIX`. When the matrix gives a
role a write or takes one away, this fails: read the role's text again in all four languages, then
correct the list. What a role reads is the Betrieb's setting (KAN-872), which the screen names once.
"""

import json
from pathlib import Path

from app.core.auth import AccessRole
from app.core.permissions import CAPABILITY_MATRIX

ROOT = Path(__file__).resolve().parents[1]
WRITES = ROOT / "frontend/apps/dms/src/modules/admin/accessRoleWrites.json"
LOCALES = ROOT / "frontend/apps/dms/src/i18n/locales"


def _listed() -> dict[str, list[str]]:
    return {role: rows for role, rows in json.loads(WRITES.read_text(encoding="utf-8")).items() if not role.startswith("_")}


def test_each_roles_list_is_what_the_matrix_lets_it_write():
    grantable = [role for role in AccessRole if role is not AccessRole.PLATFORM_ADMIN]
    listed = _listed()
    assert sorted(listed) == sorted(role.value for role in grantable)
    for role in grantable:
        enforced = sorted(name for name, cap in CAPABILITY_MATRIX.items() if role in cap.write_roles)
        assert sorted(listed[role.value]) == enforced, role.value


def test_every_role_has_its_text_in_every_language():
    for language in ("de", "fr", "it", "en"):
        texts = json.loads((LOCALES / language / "usersAdmin.json").read_text(encoding="utf-8"))
        assert sorted(texts["accessRoleSummary"]) == sorted(_listed()), language
        assert all(text.strip() for text in texts["accessRoleSummary"].values()), language
        assert texts["accessRoleReadNote"].strip(), language
