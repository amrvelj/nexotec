import { useState, type ReactNode } from 'react'
import { Alert, Group, Paper, Skeleton, Stack, Switch, Table, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Pencil, Trash2 } from 'lucide-react'
import { PrimaryActionButton, purple, radius, RowMenu, slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { LocationList, WorktimeBreakRead, WorktimeBreakWrite } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { closeOnly } from '../../../../shared/closeOnly'
import { formatHoursMinutes } from '../../../../shared/format'
import { locationsKey } from '../locations/locationOptions'
import { ConfirmDialog } from '../../../../shared/ConfirmDialog'
import { RefusalAlert } from '../../../../shared/RefusalAlert'
import { useRefusal } from '../../../../shared/useRefusal'
import { BreakDialog } from './BreakDialog'
import { SectionHead } from './SectionHead'
import { hhmm, WEEKDAYS } from './weekForm'
import { breaksQuery, workingTimeKey, worktimePath } from './workingTimeQueries'

const asSent = (row: WorktimeBreakRead): WorktimeBreakWrite => ({
  name: row.name,
  startsAt: row.startsAt,
  endsAt: row.endsAt,
  weekdays: row.weekdays,
  locationId: row.locationId,
  countsAsWorkingTime: row.countsAsWorkingTime,
})

/** The weekdays as drawn (Z.08): those the break holds on tinted, the others pale. */
function Weekdays({ held, shown }: { held: number[]; shown: readonly number[] }) {
  const { t } = useTranslation()
  return (
    <Group gap={2} wrap="nowrap" role="img" aria-label={held.map((day) => t(`locations.hours.weekdays.${day}`)).join(', ')}>
      {shown.map((day) => (
        <Text
          key={day}
          span
          fz="xs"
          fw={600}
          w={26}
          ta="center"
          style={{
            borderRadius: radius.sm,
            color: held.includes(day) ? purple[9] : slate[4],
            background: held.includes(day) ? purple[1] : undefined,
          }}
        >
          {t(`workingTime.weekdaysShort.${day}`)}
        </Text>
      ))}
    </Group>
  )
}

/**
 * «Pausen» (Z.08, FR-Z-08): the Betrieb's fixed breaks in the order of the day. «Zählt als
 * Arbeitszeit» is switched in the row; everything else in the dialog. Every write replaces the whole
 * break under its If-Match.
 */
export function BreaksSection({ dealershipId, canWrite, switcher }: { dealershipId: string; canWrite: boolean; switcher: ReactNode }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const breaks = useQuery(breaksQuery(dealershipId))
  const locations = useQuery({
    queryKey: locationsKey(dealershipId),
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations`),
    enabled: dealershipId !== '',
  })
  const { refusal, refuse, clear, reloadLabel } = useRefusal('workingTime.saveError')
  const [dialog, setDialog] = useState<{ entry: WorktimeBreakRead | null } | null>(null)
  const [deleting, setDeleting] = useState<WorktimeBreakRead | null>(null)
  // The rows whose switch is being saved, each with what was asked for: shown until the answer.
  const [saving, setSaving] = useState<Readonly<Record<string, boolean>>>({})

  const path = `${worktimePath(dealershipId)}/breaks`
  const refresh = () => queryClient.invalidateQueries({ queryKey: workingTimeKey(dealershipId) })
  const reload = () => {
    clear()
    setDialog(null)
    setDeleting(null)
    void refresh()
  }
  const setCounts = async (row: WorktimeBreakRead, counts: boolean) => {
    if (row.id in saving) return
    setSaving((asked) => ({ ...asked, [row.id]: counts }))
    clear()
    try {
      await api.put(`${path}/${row.id}`, { ...asSent(row), countsAsWorkingTime: counts }, { 'If-Match': String(row.version) })
      await refresh()
    } catch (err) {
      refuse(err)
    } finally {
      setSaving(({ [row.id]: _answered, ...others }) => others)
    }
  }

  const items = breaks.data?.items ?? []
  // Sunday only where a break holds on it: a garage is closed then.
  const shownDays = WEEKDAYS.filter((day) => day < 7 || items.some((row) => row.weekdays.includes(7)))
  const title = t('workingTime.breaks.title')
  // The locations too: without them the dialog could not offer one.
  const failed = [breaks, locations].find((query) => query.isError)

  return (
    <Stack gap="md" component="section" aria-label={title}>
      <SectionHead
        switcher={switcher}
        text={`${t('workingTime.breaks.intro')} ${t('workingTime.breaks.fromToday')}`}
        action={
          canWrite && <PrimaryActionButton onClick={() => setDialog({ entry: null })}>{t('workingTime.breaks.add')}</PrimaryActionButton>
        }
      />
      {failed && (
        <Alert color="red" role="alert">
          {apiRefusalText(t, failed.error, 'workingTime.loadError')}
        </Alert>
      )}
      <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={reload} onClose={clear} />
      {breaks.isLoading && <Skeleton height={200} radius="md" />}
      {breaks.data && items.length === 0 && (
        <Paper withBorder radius="md" p="lg">
          <Text c="dimmed" fz="sm" ta="center">
            {t('workingTime.breaks.empty')}
          </Text>
        </Paper>
      )}
      {items.length > 0 && (
        <Paper withBorder radius="md">
          <Table.ScrollContainer minWidth={980}>
            <Table aria-label={title} verticalSpacing="sm" horizontalSpacing="md">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t('workingTime.breaks.columns.name')}</Table.Th>
                  <Table.Th>{t('workingTime.startsAt')}</Table.Th>
                  <Table.Th>{t('workingTime.endsAt')}</Table.Th>
                  <Table.Th>{t('workingTime.breaks.columns.duration')}</Table.Th>
                  <Table.Th>{t('workingTime.breaks.columns.weekdays')}</Table.Th>
                  <Table.Th>{t('workingTime.breaks.location')}</Table.Th>
                  <Table.Th>{t('workingTime.breaks.counts')}</Table.Th>
                  {canWrite && <Table.Th aria-label={t('workingTime.actions')} w={44} />}
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {items.map((row) => {
                  const counts = saving[row.id] ?? row.countsAsWorkingTime
                  const effect = t(counts ? 'workingTime.breaks.notTakenOff' : 'workingTime.breaks.takenOff')
                  return (
                    <Table.Tr key={row.id}>
                      <Table.Td fw={600} miw={140} maw={280} style={{ overflowWrap: 'break-word' }}>
                        {row.name}
                      </Table.Td>
                      <Table.Td ff="monospace">{hhmm(row.startsAt)}</Table.Td>
                      <Table.Td ff="monospace">{hhmm(row.endsAt)}</Table.Td>
                      <Table.Td ff="monospace">{formatHoursMinutes(row.minutes)}</Table.Td>
                      <Table.Td>
                        <Weekdays held={row.weekdays} shown={shownDays} />
                      </Table.Td>
                      <Table.Td>{row.locationId ? row.locationLabel : t('workingTime.breaks.everywhere')}</Table.Td>
                      <Table.Td>
                        {canWrite ? (
                          <Switch
                            checked={counts}
                            aria-busy={row.id in saving || undefined}
                            onChange={(event) => void setCounts(row, event.currentTarget.checked)}
                            aria-label={t('workingTime.breaks.countsNamed', { name: row.name })}
                            label={effect}
                            styles={{ label: { color: slate[5], whiteSpace: 'nowrap' } }}
                          />
                        ) : (
                          effect
                        )}
                      </Table.Td>
                      {canWrite && (
                        <Table.Td>
                          <RowMenu
                            ariaLabel={t('workingTime.actionsNamed', { name: row.name })}
                            groups={{
                              edit: [
                                { label: t('workingTime.edit'), icon: <Pencil size={16} />, onClick: () => setDialog({ entry: row }), shortcut: 'edit' },
                              ],
                              destructive: [{ label: t('workingTime.delete'), icon: <Trash2 size={16} />, onClick: () => setDeleting(row) }],
                            }}
                          />
                        </Table.Td>
                      )}
                    </Table.Tr>
                  )
                })}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Paper>
      )}
      <Alert color="blue" variant="light">
        {t('workingTime.breaks.law')}
      </Alert>

      {dialog && (
        <BreakDialog
          entry={dialog.entry}
          locations={(locations.data?.items ?? []).filter((location) => location.isActive)}
          onClose={() => setDialog(closeOnly(dialog))}
          onReload={reload}
          onSave={async (body) => {
            if (dialog.entry) await api.put(`${path}/${dialog.entry.id}`, body, { 'If-Match': String(dialog.entry.version) })
            else await api.post(path, body)
            setDialog(closeOnly(dialog))
            await refresh()
          }}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t('workingTime.breaks.deleteTitle')}
          body={t('workingTime.breaks.deleteBody', { name: deleting.name })}
          actionLabel={t('workingTime.delete')}
          fallbackKey="workingTime.saveError"
          onClose={() => setDeleting(closeOnly(deleting))}
          onReload={reload}
          onConfirm={async () => {
            await api.delete(`${path}/${deleting.id}`, { 'If-Match': String(deleting.version) })
            setDeleting(closeOnly(deleting))
            await refresh()
          }}
        />
      )}
    </Stack>
  )
}
