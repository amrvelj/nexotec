import { useCallback, useState } from 'react'
import { Alert, Button, Group, Select, SimpleGrid, Stack, Table, Text } from '@mantine/core'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { CalendarDays, Palmtree, Pencil, Plus, Trash2 } from 'lucide-react'
import { RowMenu } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { ClosureCreate, ClosureKind, ClosureList, ClosureRead, HolidayCalendarList, HolidayDateList } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { closeOnly } from '../../../../shared/closeOnly'
import { ConfirmDialog } from '../../../../shared/ConfirmDialog'
import { formatDateOnly, todayLocalIsoDate } from '../../../../shared/format'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { SectionCard } from '../business/SectionCard'
import { useRecordForm } from '../business/useRecordForm'
import { workingTimeKey } from '../workingTime/workingTimeQueries'
import { ClosureDialog } from './ClosureDialog'
import { CLOSURE_KINDS, closureDays, closureHolidaysPath, closureHolidaysQuery, closureNote, closuresPath, enteredHolidays } from './closures'
import { CompanyHolidaysDialog } from './CompanyHolidaysDialog'
import { calendarOptions, closuresKey, holidayCalendarsKey, holidayDatesKey, holidayLabel } from './locationOptions'
import type { SectionProps } from './LocationSections'
import { RemoveClosureDialog } from './RemoveClosureDialog'
import { useLocationPatch } from './useLocationPatch'

type OpenDialog =
  | { of: 'entry'; entry: ClosureRead | null }
  | { of: 'removal'; entry: ClosureRead }
  | { of: 'people'; entry: ClosureRead; moved: boolean }
  // Betriebsferien became a free day while people have holidays entered from them.
  | { of: 'withdrawal'; entry: ClosureRead; count: number }

const GROUP_TEXTS: Record<ClosureKind, { title: string; hint: string; none: string }> = {
  extra_free_day: {
    title: 'locations.holidays.ownDays',
    hint: 'locations.holidays.ownDaysHint',
    none: 'locations.holidays.noOwnDays',
  },
  company_holidays: {
    title: 'locations.holidays.companyHolidays',
    hint: 'locations.holidays.companyHolidaysHint',
    none: 'locations.holidays.noCompanyHolidays',
  },
}

/**
 * The site's closed days: the cantonal holidays of the calendar it picks, this year's and next year's
 * (platform reference data, never typed by the dealer), then its own: extra free days and
 * Betriebsferien (KAN-1882). The calendar is saved with the location (If-Match); a closure is its own
 * record. After Betriebsferien were entered or moved the manager is asked for the people's holidays,
 * which worktime writes in a step of its own (ADR-047).
 */
export function HolidaysClosuresSection({ location, dealershipId, canWrite }: SectionProps) {
  const { t, i18n } = useTranslation()
  const hint = useFieldHint()
  const queryClient = useQueryClient()
  const idempotency = useIdempotencyKey()
  const { byStaff, activated } = useAdministeredDealership()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const thisYear = Number(todayLocalIsoDate().slice(0, 4))
  const years = [thisYear, thisYear + 1]
  const toForm = useCallback((l: typeof location) => ({ calendarId: l.holidayCalendarId }), [])
  const { form, set, dirty, markSaved, loaded } = useRecordForm(location, toForm)
  const patch = useLocationPatch(dealershipId, location.id)

  const calendars = useQuery({ queryKey: holidayCalendarsKey, queryFn: () => api.get<HolidayCalendarList>('/holiday-calendars') })
  const shownCalendar = form.calendarId
  const dates = useQueries({
    queries: years.map((year) => ({
      queryKey: holidayDatesKey(shownCalendar ?? '', year),
      queryFn: () => api.get<HolidayDateList>(`/holiday-calendars/${shownCalendar}/dates?year=${year}`),
      enabled: shownCalendar !== null,
    })),
  })
  const closures = useQuery({
    queryKey: closuresKey(dealershipId, location.id),
    queryFn: () => api.get<ClosureList>(closuresPath(dealershipId, location.id)),
  })
  const [dialog, setDialog] = useState<OpenDialog | null>(null)
  const close = () => setDialog(closeOnly(dialog))

  // The people's holidays are the manager's own act, and work: not Nexotec's, and not before the activation.
  const entersHolidays = canWrite && !byStaff && activated
  const refresh = async () => {
    // A free day counts in every absence and target of the location's people. An open dialog's own list is
    // left out: its closure may just have been removed.
    void queryClient.invalidateQueries({ queryKey: workingTimeKey(dealershipId), predicate: (query) => query.queryKey[2] !== 'closures' })
    await queryClient.invalidateQueries({ queryKey: closuresKey(dealershipId, location.id) })
  }
  const reload = () => {
    setDialog(null)
    void refresh()
  }
  const save = async (entry: ClosureRead | null, body: Required<ClosureCreate>) => {
    const path = closuresPath(dealershipId, location.id)
    // Asked before the change: afterwards the closure proposes nobody's holidays any more.
    const stranded =
      entersHolidays && entry?.kind === 'company_holidays' && body.kind !== 'company_holidays'
        ? enteredHolidays((await queryClient.fetchQuery({ ...closureHolidaysQuery(dealershipId, entry.id), staleTime: 0 })).people).removable.length
        : 0
    const saved = entry
      ? await api.patch<ClosureRead>(`${path}/${entry.id}`, body, { 'If-Match': String(entry.version) })
      : await api.post<ClosureRead>(path, body, idempotency.headers(body))
    idempotency.renew()
    const moved = entry?.kind === 'company_holidays' && (entry.startsOn !== saved.startsOn || entry.endsOn !== saved.endsOn)
    const asksForPeople = entersHolidays && saved.kind === 'company_holidays' && (entry?.kind !== 'company_holidays' || moved)
    const next: OpenDialog | null = asksForPeople
      ? { of: 'people', entry: saved, moved }
      : stranded > 0
        ? { of: 'withdrawal', entry: saved, count: stranded }
        : null
    setDialog((open) => (open === dialog ? next : open))
    await refresh()
  }

  const changes = form.calendarId !== loaded.holidayCalendarId ? { holidayCalendarId: form.calendarId } : {}
  const failed = [...dates, closures].find((query) => query.isError)
  return (
    <SectionCard
      title={t('locations.holidays.title')}
      icon={<CalendarDays size={20} />}
      onSave={canWrite ? () => patch.save({ changes, version: loaded.version }, { onSuccess: markSaved }) : undefined}
      dirty={dirty && Object.keys(changes).length > 0}
      saving={patch.saving}
      error={patch.error}
      onDismissError={patch.clearError}
      saved={patch.saved}
    >
      <Stack gap="md">
        <Select
          {...hint(t('locations.holidays.calendar'), t('locations.holidays.calendarHint'))}
          data={calendarOptions(calendars.data?.items ?? [], i18n.language)}
          value={form.calendarId}
          onChange={(v) => set('calendarId', v)}
          placeholder={t('locations.holidays.noCalendar')}
          searchable
          clearable
          readOnly={!canWrite}
        />
        {failed && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, failed.error, 'locations.loadError')}
          </Alert>
        )}
        {shownCalendar && (
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            {dates.map((query, index) => query.data && <HolidayTable key={years[index]} year={years[index]} items={query.data.items} />)}
          </SimpleGrid>
        )}
        {canWrite && (
          <Group justify="flex-end">
            <Button size="xs" variant="light" leftSection={<Plus size={14} />} onClick={() => setDialog({ of: 'entry', entry: null })}>
              {t('locations.holidays.addClosure')}
            </Button>
          </Group>
        )}
        {closures.data &&
          CLOSURE_KINDS.map((kind) => {
            const texts = GROUP_TEXTS[kind]
            const rows = closures.data.items.filter((row) => row.kind === kind)
            return (
              <div key={kind}>
                <Text fw={600} fz="sm">
                  {t(texts.title)}
                </Text>
                <Text c="dimmed" fz="xs" mb={4}>
                  {t(texts.hint)}
                </Text>
                {rows.length === 0 ? (
                  <Text c="dimmed" fz="sm" fs="italic">
                    {t(texts.none)}
                  </Text>
                ) : (
                  <Table aria-label={t(texts.title)} verticalSpacing={4}>
                    <Table.Tbody>
                      {rows.map((row) => {
                        const note = closureNote(row, t)
                        return (
                          <Table.Tr key={row.id}>
                            <Table.Td w={320}>
                              {closureDays(row, t, locale)}
                              {note && (
                                <Text span c="dimmed" fz="sm">
                                  {' '}
                                  ({note})
                                </Text>
                              )}
                            </Table.Td>
                            <Table.Td>{row.reason}</Table.Td>
                            {canWrite && (
                              <Table.Td w={44}>
                                <RowMenu
                                  ariaLabel={t('locations.holidays.rowActions', { name: row.reason })}
                                  groups={{
                                    edit: [
                                      {
                                        label: t('locations.holidays.editClosure'),
                                        icon: <Pencil size={14} />,
                                        onClick: () => setDialog({ of: 'entry', entry: row }),
                                      },
                                    ],
                                    createFrom:
                                      entersHolidays && kind === 'company_holidays'
                                        ? [
                                            {
                                              label: t('locations.holidays.people.action'),
                                              icon: <Palmtree size={14} />,
                                              onClick: () => setDialog({ of: 'people', entry: row, moved: false }),
                                            },
                                          ]
                                        : [],
                                    destructive: [
                                      {
                                        label: t('locations.holidays.removeClosure'),
                                        icon: <Trash2 size={14} />,
                                        onClick: () => setDialog({ of: 'removal', entry: row }),
                                      },
                                    ],
                                  }}
                                />
                              </Table.Td>
                            )}
                          </Table.Tr>
                        )
                      })}
                    </Table.Tbody>
                  </Table>
                )}
              </div>
            )
          })}
      </Stack>
      {dialog?.of === 'entry' && (
        <ClosureDialog entry={dialog.entry} onClose={close} onReload={reload} onSave={(body) => save(dialog.entry, body)} />
      )}
      {dialog?.of === 'people' && (
        <CompanyHolidaysDialog dealershipId={dealershipId} closure={dialog.entry} moved={dialog.moved} onClose={close} />
      )}
      {dialog?.of === 'removal' && (
        <RemoveClosureDialog
          dealershipId={dealershipId}
          closure={dialog.entry}
          entersHolidays={entersHolidays}
          onClose={close}
          onReload={reload}
          onRemoved={async () => {
            close()
            await refresh()
          }}
        />
      )}
      {dialog?.of === 'withdrawal' && (
        <ConfirmDialog
          title={t('locations.holidays.withdraw.title')}
          body={t('locations.holidays.withdraw.body', { name: dialog.entry.reason, count: dialog.count })}
          actionLabel={t('locations.holidays.withdraw.action')}
          fallbackKey="locations.holidays.withdraw.saveError"
          onClose={close}
          onReload={reload}
          onConfirm={async () => {
            await api.post(`${closureHolidaysPath(dealershipId, dialog.entry.id)}/withdrawal`)
            close()
            await refresh()
          }}
        />
      )}
    </SectionCard>
  )
}

function HolidayTable({ year, items }: { year: number; items: HolidayDateList['items'] }) {
  const { t, i18n } = useTranslation()
  const title = t('locations.holidays.year', { year })
  return (
    <div>
      <Text fw={600} fz="sm" mb={4}>
        {title}
      </Text>
      <Table withRowBorders={false} verticalSpacing={2} aria-label={title}>
        <Table.Tbody>
          {items.map((d) => (
            <Table.Tr key={`${d.code}-${d.date}`}>
              <Table.Td w={120}>{formatDateOnly(d.date, toSwissLocale(i18n.language as SupportedLanguage))}</Table.Td>
              <Table.Td>
                {holidayLabel(d, i18n.language)}
                {d.afternoonOnly && (
                  <Text span c="dimmed" fz="sm">
                    {' '}
                    ({t('locations.holidays.afternoonOnly')})
                  </Text>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </div>
  )
}
