import { useTranslation } from 'react-i18next'
import { Outlet } from 'react-router-dom'
import { useSetBreadcrumb } from '@nexotec/ui-kit'
import { useAuth } from '../auth/AuthContext'
import { useMayAdministerBetrieb } from '../auth/administrationAccess'
import { CommissioningGate } from '../shared/commissioning/CommissioningGate'
import { ScreenRefusal } from './ScreenRefusal'

/**
 * Layout route over every «Verwaltung» address (KAN-910 criterion 9; D-A-45,
 * D-A-46): a user who holds neither the active Betrieb's Betriebs-Admin flag
 * nor platform staff's role sees one page saying the screen belongs to the
 * Betriebs-Admin, with a way to the Dashboard — not the screen or its tabs.
 *
 * Presentation only: every endpoint behind these screens keeps its own
 * permission-matrix row and stays the boundary (FR-A-59, A-RULE-7). KAN-914
 * PR-1 adds the names of the Betrieb's Betriebs-Admins to this page.
 */
export function RequireBetriebsAdmin() {
  const { loading } = useAuth()
  const mayAdminister = useMayAdministerBetrieb()
  // The session is still being restored: deciding now would refuse a deep
  // link the Betriebs-Admin may well open.
  if (loading) return null
  if (!mayAdminister) return <AdministrationRefusal />
  return (
    <CommissioningGate>
      <Outlet />
    </CommissioningGate>
  )
}

function AdministrationRefusal() {
  const { t } = useTranslation()
  useSetBreadcrumb([t('shell.nav.administration')])
  return (
    <ScreenRefusal
      title={t('shell.administrationRefusal.title')}
      body={t('shell.administrationRefusal.body')}
      testId="administration-refusal"
    />
  )
}
