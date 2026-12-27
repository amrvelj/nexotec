import { Alert, Skeleton, Stack, Text, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { PartsListSection } from '../../components/partsAdmin/PartsListSection'
import { SettingRows } from '../../components/settings/SettingRows'
import { useSettingArea } from '../../components/settings/useSettings'
import { PARTS_SETTINGS_PATH, settingKeysOn } from '../../../../shared/settingScreens'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { apiRefusalText } from '../../../../shared/apiRefusal'

const REASON_KINDS = ['return', 'stock_correction', 'close_rest', 'write_off'] as const

/**
 * Verwaltung › Werkstatt › Teile (KAN-963; slice 2, sections 4 and 5: S10 and
 * the price switch). Parts' settings P7 and P1 to P6 (`SettingRows`), set here
 * and nowhere else (D-A-48); P7's checklist item leads here
 * (`shared/settingScreens.ts`). Then the units, each with «nimmt Dezimalstellen»,
 * and the four reason lists. An empty reason list is no gap: the reason is
 * then typed. Nexotec ships no figure and no reason; the units start from the
 * set copied once (ruling 196).
 *
 * At the API — the settings: any role reads, the manager writes
 * (`dealership_settings`); the lists: aftersales, parts, the auditor and the
 * manager read, the manager writes (`parts_master_data`). The screen, like all
 * of Verwaltung, opens for the Betriebs-Admin and staff only (KAN-910).
 */
export function PartsSettingsPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('parts_master_data')
  const settings = useSettingArea(dealershipId, 'parts')
  return (
    <Stack gap="md">
      {!canWrite && (
        <Text c="dimmed" fz="sm">
          {t('partsAdmin.readOnly')}
        </Text>
      )}
      <Stack gap="xs" component="section" aria-label={t('partsAdmin.settings.title')}>
        <Title order={4}>{t('partsAdmin.settings.title')}</Title>
        {settings.isError && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, settings.error, 'partsAdmin.loadError')}
          </Alert>
        )}
        {settings.isLoading && <Skeleton height={160} radius="md" />}
        {settings.data && (
          <SettingRows
            dealershipId={dealershipId}
            data={settings.data}
            keys={settingKeysOn(PARTS_SETTINGS_PATH)}
            onReload={() => void settings.refetch()}
          />
        )}
      </Stack>
      <PartsListSection dealershipId={dealershipId} list="units" canWrite={canWrite} />
      <div>
        <Title order={4}>{t('partsAdmin.reasons.title')}</Title>
        <Text c="dimmed" fz="sm">
          {t('partsAdmin.reasons.note')}
        </Text>
      </div>
      {REASON_KINDS.map((kind) => (
        <PartsListSection
          key={kind}
          dealershipId={dealershipId}
          list="reasons"
          kind={kind}
          canWrite={canWrite}
          headingOrder={5}
        />
      ))}
    </Stack>
  )
}
