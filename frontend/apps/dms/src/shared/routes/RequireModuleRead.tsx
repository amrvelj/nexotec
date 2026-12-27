import { useTranslation } from 'react-i18next'
import { Outlet } from 'react-router-dom'
import { useSetBreadcrumb } from '@nexotec/ui-kit'
import { useAuth } from '../../auth/AuthContext'
import { MODULE_SCREENS, readsScreen, type ModuleScreen } from '../../auth/moduleScreens'
import { ScreenRefusal } from './ScreenRefusal'

/**
 * Layout route for a module's screens (KAN-872, ADR-348; ADR-320: a refused screen says so): a
 * user whose roles may not read the module in this Betrieb sees one page saying so, instead of a
 * screen whose every request the API would answer with 403. Inside `RequireEntitlement`, which
 * answers first for a Betrieb without the module. Never around the technician's phone
 * (`/workshop`): his own work, not a reading of the workshop. Presentation only.
 */
export function RequireModuleRead({ screen }: { screen: ModuleScreen }) {
  const { readableModules, loading } = useAuth()
  // The session is still being restored: deciding now would refuse a deep link the user may open.
  if (loading) return null
  if (!readsScreen(readableModules, screen)) return <ModuleReadRefusal screen={screen} />
  return <Outlet />
}

function ModuleReadRefusal({ screen }: { screen: ModuleScreen }) {
  const { t } = useTranslation()
  const name = t(MODULE_SCREENS[screen].labelKey)
  useSetBreadcrumb([name])
  return (
    <ScreenRefusal
      title={t('shell.moduleRefusal.title', { module: name })}
      body={t('shell.moduleRefusal.body')}
      testId="module-refusal"
    />
  )
}
