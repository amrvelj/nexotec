import { useRef, useState } from 'react'
import { Alert, Button, List, Paper, Select, Skeleton, Stack, Table, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, ApiError } from '../../../api/client'
import type { ReadAccessCellRead, ReadAccessCellWrite, ReadAccessRead, ReadModule } from '../../../api/types'
import { MODULE_SCREENS } from '../../../auth/moduleScreens'
import { useCanWrite } from '../../../auth/useCanWrite'
import { accessRoleLabel } from '../userOptions'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { apiRefusalText } from '../../../shared/apiRefusal'

/** Each module as the sidebar names it. */
const MODULE_LABEL_KEY: Record<ReadModule, string> = {
  stock: 'shell.nav.inventory',
  sales: 'shell.nav.sales',
  valuations: 'shell.nav.valuations',
  workshop: 'shell.nav.workshop',
  contacts: 'shell.nav.contacts',
  vehicles: 'shell.nav.vehicles',
}

/** The licence a module's screens need; Kontakte and Fahrzeuge need none. */
const licenceOf = (module: ReadModule): string | undefined =>
  Object.values(MODULE_SCREENS).find((screen) => screen.module === module)?.licence

type State = 'closed' | 'withoutPrices' | 'withPrices' | 'partial'

const STORED: Record<Exclude<State, 'partial'>, ReadAccessCellWrite> = {
  closed: { mayRead: false, withPrices: false },
  withoutPrices: { mayRead: true, withPrices: false },
  withPrices: { mayRead: true, withPrices: true },
}

function stateOf(cell: ReadAccessCellRead): State {
  if (cell.isPartial) return 'partial'
  if (!cell.mayRead) return 'closed'
  return cell.withPrices ? 'withPrices' : 'withoutPrices'
}

/** What the cell offers: «ohne Preise» only where the API stores it, the partial default only while it is the cell's. */
function offeredStates(cell: ReadAccessCellRead): State[] {
  return [
    ...(cell.isPartial ? (['partial'] as const) : []),
    'closed',
    ...(cell.withoutPricesAvailable ? (['withoutPrices'] as const) : []),
    'withPrices',
  ]
}

const readAccessKey = (dealershipId: string) => ['read-access', dealershipId] as const

/**
 * Dealer Administration › Leserechte (KAN-872, ADR-348; A-RULE-0): what each role may read in this
 * Betrieb, one cell per role and module — «darf nicht lesen», «darf lesen, ohne Preise», «darf
 * lesen, mit Preisen». Which cell is fixed, always readable, partial or takes no «ohne Preise» is
 * the API's answer; this page keeps no table of roles. «Auf Standard» removes the stored cell, so
 * the permission matrix decides again; on Werkstatt that is «Standard: teilweise» for parts and the
 * auditor (Anto, 2026-12-15, Q4). What a role may write stays the matrix's and is no setting.
 */
export function ReadAccessPage() {
  const { t } = useTranslation()
  const { dealershipId, ready, entitlements } = useAdministeredDealership()
  const canWrite = useCanWrite('dealership_users')
  const queryClient = useQueryClient()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const query = useQuery({
    queryKey: readAccessKey(dealershipId),
    queryFn: () => api.get<ReadAccessRead>(`/dealerships/${dealershipId}/read-access`),
    enabled: ready,
  })
  // Nexotec's own tenant has no roles to set: the API answers 404 there.
  const noBetrieb = query.error instanceof ApiError && query.error.status === 404

  const cells = query.data?.items ?? []
  const roles = [...new Set(cells.map((cell) => cell.role))]
  const modules = [...new Set(cells.map((cell) => cell.module))]
  const held = (module: ReadModule) => {
    const licence = licenceOf(module)
    return licence === undefined || entitlements.includes(licence)
  }

  /** One cell stored, or with `null` put back to its default. */
  const save = async (cell: ReadAccessCellRead, next: ReadAccessCellWrite | null) => {
    setSaving(true)
    setError(null)
    const path = `/dealerships/${dealershipId}/read-access/${cell.role}/${cell.module}`
    try {
      const updated = await (next ? api.put<ReadAccessCellRead>(path, next) : api.delete<ReadAccessCellRead>(path))
      queryClient.setQueryData<ReadAccessRead>(readAccessKey(dealershipId), (list) =>
        list
          ? { items: list.items.map((item) => (item.role === updated.role && item.module === updated.module ? updated : item)) }
          : list,
      )
    } catch (err) {
      setError(apiRefusalText(t, err, 'readAccess.saveError'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Stack gap="md">
      <Text c="dimmed" fz="sm">
        {t('readAccess.subtitle')}
      </Text>
      {noBetrieb && (
        <Alert color="blue" variant="light">
          {t('readAccess.platformTenant')}
        </Alert>
      )}
      {query.isError && !noBetrieb && (
        <Alert color="red" role="alert">
          {t('readAccess.loadError')}
        </Alert>
      )}
      {error && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {query.isLoading && <Skeleton height={420} radius="md" />}
      {query.data && (
        <>
          <Alert color="blue" variant="light">
            {/* The bullet stands outside the line: inside it, a wrapping note is wider than the box by the bullet. */}
            <List size="sm" spacing={4} pl="md" style={{ listStylePosition: 'outside' }}>
              <List.Item>{t('readAccess.notes.prices')}</List.Item>
              <List.Item>{t('readAccess.notes.looser')}</List.Item>
              <List.Item>{t('readAccess.notes.closed')}</List.Item>
              <List.Item>{t('readAccess.notes.admin')}</List.Item>
              {modules.some((module) => !held(module)) && <List.Item>{t('readAccess.moduleNotHeldNotice')}</List.Item>}
            </List>
          </Alert>
          {!canWrite && (
            <Text c="dimmed" fz="sm">
              {t('readAccess.readOnly')}
            </Text>
          )}
          <Paper withBorder radius="md">
            <Table.ScrollContainer minWidth={1120}>
              <Table verticalSpacing="sm" aria-label={t('readAccess.tableLabel')}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th scope="col">{t('readAccess.columns.role')}</Table.Th>
                    {modules.map((module) => (
                      <Table.Th key={module} scope="col">
                        {t(MODULE_LABEL_KEY[module])}
                        {!held(module) && (
                          <Text c="dimmed" fz="xs" fw={400}>
                            {t('readAccess.moduleNotHeld')}
                          </Text>
                        )}
                      </Table.Th>
                    ))}
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {roles.map((role) => (
                    <Table.Tr key={role}>
                      <Table.Th scope="row" fw={500} style={{ verticalAlign: 'top' }}>
                        {accessRoleLabel(t, role)}
                      </Table.Th>
                      {modules.map((module) => {
                        const cell = cells.find((item) => item.role === role && item.module === module)
                        return (
                          <Table.Td key={module} style={{ verticalAlign: 'top' }}>
                            {cell && <ReadAccessCell cell={cell} canWrite={canWrite} saving={saving} onSave={save} />}
                          </Table.Td>
                        )
                      })}
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          </Paper>
        </>
      )}
    </Stack>
  )
}

function ReadAccessCell({
  cell,
  canWrite,
  saving,
  onSave,
}: {
  cell: ReadAccessCellRead
  canWrite: boolean
  saving: boolean
  onSave: (cell: ReadAccessCellRead, next: ReadAccessCellWrite | null) => Promise<void>
}) {
  const { t } = useTranslation()
  const field = useRef<HTMLInputElement>(null)
  const names = { role: accessRoleLabel(t, cell.role), module: t(MODULE_LABEL_KEY[cell.module]) }
  const state = stateOf(cell)
  const stateLabel = (value: State) => t(`readAccess.state.${value}`)

  if (cell.alwaysReadable) return <Text fz="sm">{t('readAccess.alwaysReadable')}</Text>

  const hint = cell.isFixed
    ? t('readAccess.fixed')
    : cell.isPartial
      ? t('readAccess.partialHint')
      : cell.isDefault
        ? t('readAccess.default')
        : null
  if (cell.isFixed || !canWrite) {
    return (
      <>
        <Text fz="sm">{stateLabel(state)}</Text>
        {hint && (
          <Text c="dimmed" fz="xs">
            {hint}
          </Text>
        )}
      </>
    )
  }
  return (
    <Stack gap={4} align="flex-start">
      <Select
        ref={field}
        size="xs"
        w="100%"
        // The longest setting whole in every language: «mit» and «ohne Preise» differ at its end.
        miw={192}
        aria-label={t('readAccess.cellLabel', names)}
        data={offeredStates(cell).map((value) => ({ value, label: stateLabel(value) }))}
        value={state}
        allowDeselect={false}
        // Read-only, not disabled, while a save runs: the field keeps the keyboard's focus.
        readOnly={saving}
        onChange={(value) => {
          if (value && value !== 'partial' && value !== state) void onSave(cell, STORED[value as Exclude<State, 'partial'>])
        }}
        description={hint}
        inputWrapperOrder={['input', 'description']}
      />
      {!cell.isDefault && (
        <Button
          size="compact-xs"
          variant="subtle"
          disabled={saving}
          aria-label={t('readAccess.resetLabel', names)}
          onClick={() => {
            // The button goes with the setting: the field takes the focus over, so it stays in the cell.
            field.current?.focus()
            void onSave(cell, null)
          }}
        >
          {t('readAccess.reset')}
        </Button>
      )}
    </Stack>
  )
}
