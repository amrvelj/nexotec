import { useState } from 'react'
import { Alert, Button, Group, Paper, Skeleton, Stack, Table, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, PrimaryActionButton } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type {
  AreaSettingsRead,
  LabourRateCategoryList,
  ServicePackageList,
  ServicePackageRead,
  ServicePackageWrite,
} from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { entryName } from '../../../shared/displayNames'
import { useRefusal } from '../../../shared/useRefusal'
import { QuickChoiceBox } from '../components/serviceCatalogue/QuickChoiceBox'
import { QuickChoiceCell } from '../components/serviceCatalogue/QuickChoiceCell'
import { useQuickChoice } from '../components/serviceCatalogue/useQuickChoice'
import { ServicePackageDialog, type TimeUnitInForce } from '../components/serviceCatalogue/ServicePackageDialog'
import { useSettingArea } from '../components/settings/useSettings'
import { closeOnly } from '../../../shared/closeOnly'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatNumber } from '../../../shared/format'
import { packageTimeText } from '../../../shared/packageTime'

const TIME_UNIT = 'labour_rates.time_unit'
const WORK_UNITS_PER_HOUR = 'labour_rates.work_units_per_hour'

const catalogueKey = (dealershipId: string) => ['service-catalogue', dealershipId]

/** O18/O19 of the Betrieb itself (a package is Betrieb-wide; ruling 183). Not set: hours. */
function unitOf(settings: AreaSettingsRead | undefined): TimeUnitInForce {
  const slot = (key: string) => settings?.settings.find((setting) => setting.declaration.key === key)?.dealership
  const unit = slot(TIME_UNIT)
  const perHour = slot(WORK_UNITS_PER_HOUR)
  if (unit?.isSet && unit.value?.choice === 'work_units') {
    return { unit: 'work_units', workUnitsPerHour: perHour?.isSet ? (perHour.value?.number ?? null) : null }
  }
  return { unit: 'hours', workUnitsPerHour: null }
}

/**
 * Dealer Administration › Service catalogue (KAN-818, S1 of Aftersales slice 1;
 * section 3.10, ruling 182). A package is a named piece of work: labour
 * positions with a fixed time and a labour category, «Prüfung nötig» per
 * labour position, text positions, and — slice 2, 3.10 (KAN-964 PR-6) —
 * article positions with a quantity, priced on the job with the price of that day; its name typed once with an optional
 * name per language (ruling 176). The time is typed and shown in the
 * Betrieb's unit, hours or work units (ruling 183). The data is Aftersales';
 * the screen is here (A-RULE-0).
 *
 * The desk reads (it puts a package onto a job); the manager writes
 * (`service_packages`). A package is never deleted: set inactive, it is not
 * offered for a new job, and no order that holds its positions changes
 * (check 45). Nexotec ships no package (ruling 174).
 *
 * KAN-1667: the box above the table and its column «Schnellwahl» hold the packages a workshop order
 * offers as buttons, in their order: at most twelve, none marked by Nexotec. A click saves at once.
 */
export function ServicePackagesPage() {
  const { dealershipId } = useAdministeredDealership()
  // Another Betrieb is another catalogue: nothing opened, clicked or refused in the one before stays.
  return <ServiceCatalogue key={dealershipId} dealershipId={dealershipId} />
}

function ServiceCatalogue({ dealershipId }: { dealershipId: string }) {
  const { t, i18n } = useTranslation()
  const canWrite = useCanWrite('service_packages')
  const queryClient = useQueryClient()
  const base = `/dealerships/${dealershipId}`
  const enabled = dealershipId !== ''

  const packagesKey = [...catalogueKey(dealershipId), 'packages']
  const packages = useQuery({
    queryKey: packagesKey,
    queryFn: () => api.get<ServicePackageList>(`${base}/aftersales/service-packages`),
    enabled,
  })
  const categories = useQuery({
    queryKey: [...catalogueKey(dealershipId), 'categories'],
    queryFn: () => api.get<LabourRateCategoryList>(`${base}/labour-rate-categories`),
    enabled,
  })
  const settings = useSettingArea(dealershipId, 'labour_rates')
  const unitInForce = unitOf(settings.data)

  const { refusal, refuse, clear, reloadLabel } = useRefusal('serviceCatalogue.saveError')
  const [dialog, setDialog] = useState<{ pkg: ServicePackageRead | null } | null>(null)
  const quickChoice = useQuickChoice(dealershipId, packagesKey, packages.data)
  // A package set inactive leaves the «Schnellwahl», whose version moves with it: no change of the list
  // until the catalogue is read again.
  const [savingPackage, setSavingPackage] = useState(false)
  const createKey = useIdempotencyKey()

  const refresh = () => queryClient.invalidateQueries({ queryKey: catalogueKey(dealershipId) })
  const reload = () => {
    clear()
    setDialog(null)
    void refresh()
  }
  const save = async (pkg: ServicePackageRead | null, body: ServicePackageWrite) => {
    setSavingPackage(true)
    try {
      if (pkg) {
        await api.put(`${base}/aftersales/service-packages/${pkg.id}`, body, { 'If-Match': String(pkg.version) })
      } else {
        const path = `${base}/aftersales/service-packages`
        await api.post(path, body, createKey.headers([path, body]))
        createKey.renew()
      }
      await refresh()
    } finally {
      setSavingPackage(false)
    }
  }
  const toggleActive = async (pkg: ServicePackageRead) => {
    clear()
    try {
      await save(pkg, {
        name: pkg.name,
        nameTranslations: pkg.nameTranslations,
        isActive: !pkg.isActive,
        positions: pkg.positions.map((position) => ({
          id: position.id,
          kind: position.kind,
          text: position.text,
          labourCategoryId: position.labourCategoryId,
          time: position.time?.quantity ?? null,
          timeUnit: position.time?.unit ?? null,
          checkNeeded: position.checkNeeded,
          articleId: position.article?.articleId ?? null,
          quantity: position.article?.quantity ?? null,
        })),
      })
    } catch (err) {
      refuse(err)
    }
  }

  const loadError = [packages, categories].find((query) => query.isError)
  const loading = [packages, categories, settings].some((query) => query.isLoading)
  const rows = packages.data?.items ?? []
  const nameOf = (packageId: string) => {
    const pkg = rows.find((row) => row.id === packageId)
    return pkg ? entryName(pkg, i18n.language) : ''
  }
  const changeQuickChoice = canWrite ? quickChoice.change : undefined
  const quickChoiceHeld = quickChoice.held || savingPackage

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <Text c="dimmed" fz="sm">
          {t('serviceCatalogue.subtitle')}
        </Text>
        {canWrite && (
          <PrimaryActionButton onClick={() => setDialog({ pkg: null })} disabled={!categories.data}>
            {t('serviceCatalogue.add')}
          </PrimaryActionButton>
        )}
      </Group>
      {loadError && (
        <Alert color="red" role="alert">
          {apiRefusalText(t, loadError.error, 'serviceCatalogue.loadError')}
        </Alert>
      )}
      <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={reload} onClose={clear} />
      <RefusalAlert refusal={quickChoice.refusal} reloadLabel={reloadLabel} onReload={reload} onClose={quickChoice.clearRefusal} />
      {loading && <Skeleton height={240} radius="md" />}
      {!loading && !canWrite && (
        <Text c="dimmed" fz="sm">
          {t('serviceCatalogue.readOnly')}
        </Text>
      )}
      {!loading && settings.data && (
        <Text fz="sm" c="dimmed">
          {unitInForce.unit === 'work_units'
            ? t('serviceCatalogue.unitInForce.work_units', { perHour: formatNumber(Number(unitInForce.workUnitsPerHour ?? 0)) })
            : t('serviceCatalogue.unitInForce.hours')}
        </Text>
      )}
      {packages.data && rows.length === 0 && (
        <Text c="dimmed" fz="sm">
          {t('serviceCatalogue.empty')}
        </Text>
      )}
      {rows.length > 0 && (
        <QuickChoiceBox
          packageIds={quickChoice.packageIds}
          maximum={quickChoice.maximum}
          nameOf={nameOf}
          onChange={changeQuickChoice}
          held={quickChoiceHeld}
        />
      )}
      {rows.length > 0 && (
        <Paper withBorder radius="md">
          <Table aria-label={t('serviceCatalogue.title')} verticalSpacing="xs">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t('serviceCatalogue.columns.name')}</Table.Th>
                <Table.Th>{t('serviceCatalogue.columns.positions')}</Table.Th>
                <Table.Th>{t('serviceCatalogue.columns.time')}</Table.Th>
                <Table.Th>{t('serviceCatalogue.columns.check')}</Table.Th>
                <Table.Th>{t('serviceCatalogue.columns.status')}</Table.Th>
                <Table.Th>{t('serviceCatalogue.columns.quickChoice')}</Table.Th>
                <Table.Th aria-label={t('serviceCatalogue.columns.actions')} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((pkg) => {
                const name = entryName(pkg, i18n.language)
                const checks = pkg.positions.filter((position) => position.checkNeeded).length
                return (
                  <Table.Tr key={pkg.id}>
                    <Table.Td>
                      <Text fz="sm" fw={500}>
                        {name}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      {t('serviceCatalogue.positionCount', {
                        count: pkg.positions.length,
                        labour: pkg.positions.filter((position) => position.kind === 'labour').length,
                      })}
                      {pkg.positions.some((position) => position.kind === 'article') && (
                        <Text fz="xs" c="dimmed">
                          {t('serviceCatalogue.articleCount', {
                            count: pkg.positions.filter((position) => position.kind === 'article').length,
                          })}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>{packageTimeText(t, pkg)}</Table.Td>
                    <Table.Td>{checks > 0 ? <Badge tone="purple">{t('serviceCatalogue.checkBadge')}</Badge> : '–'}</Table.Td>
                    <Table.Td>
                      {pkg.isActive ? (
                        <Badge tone="success">{t('serviceCatalogue.status.active')}</Badge>
                      ) : (
                        <Badge tone="slate">{t('serviceCatalogue.status.inactive')}</Badge>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <QuickChoiceCell
                        name={name}
                        isActive={pkg.isActive}
                        packageId={pkg.id}
                        packageIds={quickChoice.packageIds}
                        maximum={quickChoice.maximum}
                        onChange={changeQuickChoice}
                        held={quickChoiceHeld}
                      />
                    </Table.Td>
                    <Table.Td>
                      {canWrite && (
                        <Group gap="xs" justify="flex-end" wrap="nowrap">
                          <Button
                            size="compact-xs"
                            variant="default"
                            aria-label={t('serviceCatalogue.editNamed', { name })}
                            onClick={() => setDialog({ pkg })}
                          >
                            {t('serviceCatalogue.edit')}
                          </Button>
                          <Button
                            size="compact-xs"
                            variant="subtle"
                            aria-label={t(pkg.isActive ? 'serviceCatalogue.deactivateNamed' : 'serviceCatalogue.activateNamed', {
                              name,
                            })}
                            onClick={() => void toggleActive(pkg)}
                          >
                            {t(pkg.isActive ? 'serviceCatalogue.deactivate' : 'serviceCatalogue.activate')}
                          </Button>
                        </Group>
                      )}
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
        </Paper>
      )}
      {dialog && (
        <ServicePackageDialog
          dealershipId={dealershipId}
          pkg={dialog.pkg}
          categories={categories.data?.items ?? []}
          unitInForce={unitInForce}
          onClose={() => setDialog(null)}
          onSave={async (body) => {
            await save(dialog.pkg, body)
            // Another package set inactive meanwhile saves through `save` too: it closes no dialog.
            setDialog(closeOnly(dialog))
          }}
        />
      )}
    </Stack>
  )
}
