import { Alert, Skeleton, Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../../../api/client'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { SettingRows } from '../../components/settings/SettingRows'
import { useSettingArea } from '../../components/settings/useSettings'
import { BASE_VALUES_PATH, settingAreasOn, settingKeysOn } from '../../../../shared/settingScreens'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'

/**
 * Verwaltung › Erweitert › Grundwerte (KAN-910 criterion 26, D-A-48): the values several screens
 * read — the time unit, the work units per hour, net or with VAT, the billing step, the planner's
 * grid and slot — set here and nowhere else. The settings store keeps them in three areas
 * (KAN-805), so the page reads three and shows a block for each; which keys, is said in
 * `shared/settingScreens.ts`. The screens that depend on one show it in a line and lead here.
 *
 * Every role reads at the API, the manager writes (`dealership_settings`); the areas belong to
 * the Aftersales module, and a Betrieb without it has none (404).
 */
export function BaseValuesPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('dealership_settings')
  return (
    <Stack gap="lg">
      {!canWrite && (
        <Text c="dimmed" fz="sm">
          {t('settings.readOnly')}
        </Text>
      )}
      {settingAreasOn(BASE_VALUES_PATH).map((area) => (
        <AreaBlock key={area} dealershipId={dealershipId} area={area} />
      ))}
    </Stack>
  )
}

function AreaBlock({ dealershipId, area }: { dealershipId: string; area: string }) {
  const { t } = useTranslation()
  const query = useSettingArea(dealershipId, area)
  const notFound = query.error instanceof ApiError && query.error.status === 404
  const title = t(`settings.areas.${area}`)
  return (
    <Stack gap="xs" component="section" aria-label={title}>
      <Title order={3} fz="md">
        {title}
      </Title>
      {notFound && (
        <Alert color="blue" variant="light">
          {t('settings.areaNotFound')}
        </Alert>
      )}
      {query.isError && !notFound && (
        <Alert color="red" role="alert">
          {t('settings.loadError')}
        </Alert>
      )}
      {query.isLoading && <Skeleton height={120} radius="md" />}
      {query.data && (
        <SettingRows
          dealershipId={dealershipId}
          data={query.data}
          keys={settingKeysOn(BASE_VALUES_PATH, area)}
          onReload={() => void query.refetch()}
        />
      )}
    </Stack>
  )
}
