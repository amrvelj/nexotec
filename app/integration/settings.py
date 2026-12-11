"""Integration's own settings (KAN-217 PR-8), read from the environment with
the application's `DMS_` prefix and `.env`, as `app/core/config.py` reads its
own. Kept here because `config.py` is a preserved file (CLAUDE.md) and only
this context reads these values.

- `DMS_PUBLIC_API_BASE_URL` — the address a provider reaches this API at
  from the internet (`https://dms.example.ch`, no trailing slash, no `/v1`).
  It is not `app_base_url` (the SPA's address, which the links in a message
  carry): the two differ wherever the SPA and the API are served apart.
  Unset, no SMS names a status callback and no WhatsApp webhook URL is
  shown, so messages stay «Gesendet» and the status page says delivery
  reports are not set up (Anto, 2026-12-11, Q2).
"""

import functools
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class IntegrationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DMS_", env_file=".env", extra="ignore")

    public_api_base_url: str | None = None

    @field_validator("public_api_base_url")
    @classmethod
    def _bare_origin(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().rstrip("/")
        parts = urlsplit(value)
        if parts.scheme not in ("https", "http") or not parts.netloc or parts.query or parts.fragment:
            raise ValueError("DMS_PUBLIC_API_BASE_URL is an http(s) origin with an optional path, e.g. https://dms.example.ch")
        return value


@functools.lru_cache(maxsize=1)
def get_integration_settings() -> IntegrationSettings:
    return IntegrationSettings()


def public_api_base_url() -> str | None:
    """The API's public origin for the providers' callbacks, or None when
    this deployment has none configured."""

    return get_integration_settings().public_api_base_url
