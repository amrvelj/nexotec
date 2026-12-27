import { Navigate } from 'react-router-dom'
import { Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { PageTitle, useSetBreadcrumb } from '@nexotec/ui-kit'
import { useAuth } from '../../../auth/AuthContext'
import { advancedSectionPath } from '../../../shared/administrationMenus'
import { IntegrationDealerView } from './IntegrationDealerView'
import { IntegrationPlatformView } from './IntegrationPlatformView'

/** The dealer's integrations are a section of «Erweitert» (KAN-222, A-RULE-0, FR-A-19; KAN-910). */
export const ADMINISTRATION_INTEGRATIONS_PATH = advancedSectionPath({ id: 'integrations' })
/** Platform staff's view of every connection, unchanged in function (KAN-222). */
export const PLATFORM_PROVIDERS_PATH = '/platform/providers'

function useIsPlatformAdmin(): boolean {
  const { user } = useAuth()
  return user?.accessRoles.includes('platform_admin') ?? false
}

/**
 * `/administration/advanced/integrations` — Verwaltung › Erweitert › Integrationen:
 * the Betrieb's connections as cards by category. Manager-only at the API
 * (`integration_connections`, A-RULE-7); the entry is in Verwaltung, the
 * Betriebs-Admin's and platform staff's (KAN-910, D-A-45).
 * Platform staff work across Betriebe, so they are sent to
 * `/platform/providers`, as `/integrations` always showed them the
 * platform view.
 */
export function AdministrationIntegrationsPage() {
  if (useIsPlatformAdmin()) return <Navigate to={PLATFORM_PROVIDERS_PATH} replace />
  return <IntegrationDealerView />
}

/**
 * `/platform/providers` — every connection across every Betrieb, for
 * platform staff (the grid the old `/integrations` showed them). The
 * endpoints underneath enforce the role whatever this renders.
 */
export function PlatformProvidersPage() {
  const { t } = useTranslation()
  useSetBreadcrumb([t('shell.productName'), t('shell.nav.providers')])
  return (
    <Stack gap="md">
      <PageTitle>{t('shell.nav.providers')}</PageTitle>
      <IntegrationPlatformView />
    </Stack>
  )
}

/** The old `/integrations` route: redirects to where the screen lives now. */
export function IntegrationsRedirect() {
  return <Navigate to={useIsPlatformAdmin() ? PLATFORM_PROVIDERS_PATH : ADMINISTRATION_INTEGRATIONS_PATH} replace />
}
