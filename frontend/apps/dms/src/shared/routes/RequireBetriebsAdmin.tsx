import { Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Outlet } from 'react-router-dom'
import { useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../api/client'
import type { BetriebsAdminNameList } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { useMayAdministerBetrieb } from '../../auth/administrationAccess'
import { CommissioningGate } from '../commissioning/CommissioningGate'
import { ScreenRefusal } from './ScreenRefusal'

/**
 * Layout route over every «Verwaltung» address (KAN-910 criterion 9; D-A-45,
 * D-A-46): a user who holds neither the active Betrieb's Betriebs-Admin flag
 * nor platform staff's role sees one page saying the screen belongs to the
 * Betriebs-Admin, with a way to the Dashboard — not the screen or its tabs.
 *
 * Presentation only: every endpoint behind these screens keeps its own
 * permission-matrix row and stays the boundary (FR-A-59, A-RULE-7). The page
 * names the Betrieb's Betriebs-Admins, so the reader knows whom to ask (KAN-914).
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
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  useSetBreadcrumb([t('shell.nav.administration')])
  // A help, never a condition: until it answers, and when it does not, the page says what it says without it.
  const holders = useQuery({
    queryKey: ['dealerships', dealershipId, 'betriebs-admins'],
    queryFn: () => api.get<BetriebsAdminNameList>(`/dealerships/${dealershipId}/betriebs-admins`),
    enabled: dealershipId !== '',
  })
  const names = holders.data?.items.map((holder) => holder.displayName) ?? []
  return (
    <ScreenRefusal
      title={t('shell.administrationRefusal.title')}
      body={t('shell.administrationRefusal.body')}
      whom={
        names.length > 0 && (
          <Text size="sm" fw={500}>
            {t('shell.administrationRefusal.holders', { count: names.length, names: names.join(', ') })}
          </Text>
        )
      }
      testId="administration-refusal"
    />
  )
}
