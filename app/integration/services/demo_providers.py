"""The demo provider is Nexotec's, not a dealer's (KAN-1637, ADR-502).

`auto_i_dat_mock` answers invented vehicle data for local development, the
tests and the staging demo. Its catalogue row is seeded on every database
(integration migration `a7c3dfebefd4`), so on production a dealer manager would
read «auto-i-dat (mock)» among the providers to connect, and on the status page.

On a production deployment it does not exist for a dealer: not in the provider
catalogue, not among the connections, not on the status page, in no expiry
notice, and never connectable; a connection to it answers 404 like one that is
not there. Nexotec staff see it everywhere (`/platform/providers`), so one that
ended up on production can be found and removed. Which deployment this is comes
from `DMS_ENVIRONMENT` alone, which fails closed: a value that does not parse
counts as production (KAN-499).

Display and access only: whether a call may run is the gateway's own rule
(`gateway.SandboxConnectionOnProductionError`, KAN-489), and on production the
gateway refuses every call to a demo provider, whatever the connection's
environment (`gateway.DemoProviderOnProductionError`, KAN-1801)."""

from sqlalchemy import ColumnElement, select, true

from app.core.deployment_environment import DeploymentEnvironment, current_deployment_environment
from app.integration.models.connection import IntegrationConnection
from app.integration.models.provider import IntegrationProvider

DEMO_PROVIDER_CODES = frozenset({"auto_i_dat_mock"})


def hidden_from_dealers(provider_code: str) -> bool:
    """Whether a dealer on this deployment is never shown this provider."""

    return (
        provider_code in DEMO_PROVIDER_CODES
        and current_deployment_environment() is DeploymentEnvironment.PRODUCTION
    )


def connection_shown_to_dealers() -> ColumnElement[bool]:
    """The connections a dealer on this deployment may see, as a WHERE clause."""

    if current_deployment_environment() is not DeploymentEnvironment.PRODUCTION:
        return true()
    return IntegrationConnection.provider_id.not_in(
        select(IntegrationProvider.id).where(IntegrationProvider.provider_code.in_(DEMO_PROVIDER_CODES))
    )
