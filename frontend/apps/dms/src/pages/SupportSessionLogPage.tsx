import { Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { StaffChangesGrid } from '../components/staffChanges/StaffChangesGrid'
import { SupportSessionLogGrid } from '../components/supportSessions/SupportSessionLogGrid'
import { useAdministeredDealership } from '../shared/useAdministeredDealership'

/**
 * Verwaltung › Erweitert › Support-Sitzungen: what Nexotec staff did in this Betrieb, two lists. KAN-221
 * PR-6 (FR-A-15; the PRD's matrix row «Support-session log»): every session they held in a user's account,
 * running or over, newest first. KAN-914 (D-A-54; the row «Changes by Nexotec»): every value they entered
 * or changed in its Verwaltung. The Betriebs-Admin reads both; anyone else is told so by the API's refusal
 * (A-RULE-7) — and the «Verwaltung» group and its screens are the Betriebs-Admin's and platform staff's
 * (KAN-910, D-A-45), anyone else gets the refusal page.
 */
export function SupportSessionLogPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  if (!dealershipId) return null
  return (
    <Stack gap="xl">
      <Stack gap="xs">
        <Title order={3}>{t('staffChanges.sessionsTitle')}</Title>
        <SupportSessionLogGrid gridKey="supportSessionLog" path={`/dealerships/${dealershipId}/support-sessions`} />
      </Stack>
      <Stack gap="xs">
        <div>
          <Title order={3}>{t('staffChanges.title')}</Title>
          <Text c="dimmed" fz="sm">
            {t('staffChanges.intro')}
          </Text>
        </div>
        <StaffChangesGrid dealershipId={dealershipId} />
      </Stack>
    </Stack>
  )
}
