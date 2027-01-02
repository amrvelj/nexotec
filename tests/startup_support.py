"""The environment of a process of its own that imports the app as a deployed one does (KAN-499, KAN-1924).

With `cwd=tmp_path` a checkout's `.env` is not read, and the process starts, or refuses to, the same way in a
session's checkout and on GitHub's machine, which has none. A process started in the checkout names every
`DMS_` value its test depends on, because that `.env` fills in the others."""

import os
from pathlib import Path

from app.core.config import get_settings

_REPO = Path(__file__).resolve().parents[1]


def startup_env(**overrides: str) -> dict[str, str]:
    """This process's environment without its `DMS_` names, plus what the app needs to start. `DMS_ENVIRONMENT`
    stays unset unless given: a process that is to start names it."""

    settings = get_settings()
    env = {k: v for k, v in os.environ.items() if not k.startswith("DMS_")}
    env.update(
        DMS_TAX_ID_ENCRYPTION_KEY=settings.tax_id_encryption_key,
        DMS_JWT_PRIVATE_KEY=settings.jwt_private_key,
        DMS_DATABASE_URL=settings.database_url,
        PYTHONPATH=str(_REPO),
    )
    env.update(overrides)
    return env
