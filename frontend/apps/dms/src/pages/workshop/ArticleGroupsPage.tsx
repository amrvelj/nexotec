import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useCanWrite } from '../../auth/useCanWrite'
import { PartsListSection } from '../../components/partsAdmin/PartsListSection'
import { useAdministeredDealership } from '../../shared/useAdministeredDealership'

/**
 * Verwaltung › Werkstatt › Artikelgruppen (KAN-963; slice 2, sections 4 and 5:
 * S9). An article names its group, so the first group is on the setup
 * checklist (`parts_article_groups`). A group carries a markup in percent —
 * none: that source of a price is skipped — and the ticks «ohne Rückfrage»
 * (ruling 85) and «paarweise» (decision 215). Nexotec ships no group.
 *
 * Aftersales, parts, the auditor and the manager read; the manager writes
 * (`parts_master_data`). The data is Parts'; the screen is here (A-RULE-0).
 */
export function ArticleGroupsPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('parts_master_data')
  return (
    <Stack gap="md">
      {!canWrite && (
        <Text c="dimmed" fz="sm">
          {t('partsAdmin.readOnly')}
        </Text>
      )}
      <PartsListSection dealershipId={dealershipId} list="articleGroups" canWrite={canWrite} />
    </Stack>
  )
}
