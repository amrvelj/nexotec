import { useState, type ReactNode } from 'react'
import { Alert, Anchor, Button, Card, Grid, Group, Stack, Text, Tooltip } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { Badge, RowMenu, type RowMenuGroups } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { WorktimePatternRead, WorktimePatternWrite, WorktimePersonPatternsRead } from '../../../../api/types'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { closeOnly } from '../../../../shared/closeOnly'
import { formatDateOnly, formatHoursMinutes, wallClockIn } from '../../../../shared/format'
import { PageLoading } from '../../../../shared/PageLoading'
import { ConfirmDialog } from '../plannerResources/PlannerDialogs'
import { PatternDialog } from './PatternDialog'
import { PatternWeek } from './PatternWeek'
import { workingDaysText } from './weekForm'
import { personPatternsPath, personPatternsQuery } from './workingTimeQueries'

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <Card withBorder radius="md" padding="lg" component="section" aria-label={title}>
      <Group justify="space-between" gap="sm" mb="sm">
        <Text component="h2" fw={600} fz="lg" m={0}>
          {title}
        </Text>
        {aside}
      </Group>
      {children}
    </Card>
  )
}

/**
 * A user's tab «Arbeitszeit» (KAN-1872; PRD Time & Absence, FR-Z-12, Z.10): the pattern in force, read
 * only, «Neues Modell ab …», the ones to come and the earlier ones. A pattern that started before today
 * is never changed, so there is nothing to type into here: one that has not is changed in its dialog.
 * `cannotEnter`: hours are kept for who works in the Betrieb now; a leaver's stay to be read.
 */
export function PersonWorkingTime({ dealershipId, userId, cannotEnter }: { dealershipId: string; userId: string; cannotEnter: boolean }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const canWrite = useCanWrite('working_patterns')
  const queryClient = useQueryClient()
  const query = personPatternsQuery(dealershipId, userId)
  const person = useQuery(query)
  const [dialog, setDialog] = useState<{ entry: WorktimePatternRead | null } | null>(null)
  const [deleting, setDeleting] = useState<WorktimePatternRead | null>(null)

  if (person.isError && !person.data) {
    return (
      <Alert color="red" role="alert">
        <Group justify="space-between">
          <Text fz="sm">{apiRefusalText(t, person.error, 'workingTime.person.loadError')}</Text>
          <Button size="compact-sm" variant="light" onClick={() => void person.refetch()}>
            {t('common.retry')}
          </Button>
        </Group>
      </Alert>
    )
  }
  if (!person.data) return <PageLoading shape="record" />

  const { current, upcoming, earlier, fullWeekMinutes, version } = person.data
  const today = wallClockIn(new Date(), 'Europe/Zurich').date
  const patterns = [...[...upcoming].reverse(), ...(current ? [current] : []), ...earlier]
  const path = personPatternsPath(dealershipId, userId)
  const ifMatch = { 'If-Match': String(version) }
  const date = (day: string) => formatDateOnly(day, locale)
  const percent = (pattern: WorktimePatternRead) => (pattern.percent === null ? null : t('workingTime.person.percent', { value: pattern.percent }))
  const daysOf = (pattern: WorktimePatternRead) =>
    workingDaysText(pattern, (weekday) => t(`workingTime.weekdaysShort.${weekday}`), t('workingTime.week.off'))
  const templateOf = (pattern: WorktimePatternRead) =>
    pattern.templateName && t(pattern.templateAdapted ? 'workingTime.person.templateAdapted' : 'workingTime.person.template', { name: pattern.templateName })

  const saved = (state: WorktimePersonPatternsRead) => queryClient.setQueryData(query.queryKey, state)
  const reload = () => {
    setDialog(null)
    setDeleting(null)
    void person.refetch()
  }
  const save = async (body: WorktimePatternWrite) => {
    if (!dialog) return
    saved(
      dialog.entry
        ? await api.put<WorktimePersonPatternsRead>(`${path}/${dialog.entry.id}`, body, ifMatch)
        : await api.post<WorktimePersonPatternsRead>(path, body, ifMatch),
    )
    setDialog(closeOnly(dialog))
  }

  const menuOf = (pattern: WorktimePatternRead) => {
    if (!canWrite || !pattern.mayChange) return null
    const groups: RowMenuGroups = {
      edit: [
        {
          label: t('workingTime.edit'),
          icon: <Pencil size={16} />,
          onClick: () => setDialog({ entry: pattern }),
          disabled: cannotEnter,
          disabledReason: cannotEnter ? t('workingTime.person.cannotEnter') : undefined,
        },
      ],
      destructive: [{ label: t('workingTime.delete'), icon: <Trash2 size={16} />, onClick: () => setDeleting(pattern) }],
    }
    return <RowMenu groups={groups} ariaLabel={t('workingTime.actionsNamed', { name: t('workingTime.person.since', { from: date(pattern.validFrom) }) })} />
  }

  const add = canWrite && (
    <Tooltip label={t('workingTime.person.cannotEnter')} disabled={!cannotEnter}>
      <span style={{ display: 'inline-block' }}>
        <Button
          variant={patterns.length === 0 ? 'filled' : 'default'}
          leftSection={<Plus size={16} />}
          disabled={cannotEnter}
          onClick={() => setDialog({ entry: null })}
        >
          {t(patterns.length === 0 ? 'workingTime.person.first' : 'workingTime.person.add')}
        </Button>
      </span>
    </Tooltip>
  )

  const line = (pattern: WorktimePatternRead) => {
    const span = pattern.validTo
      ? t('workingTime.person.range', { from: date(pattern.validFrom), to: date(pattern.validTo) })
      : t('workingTime.person.since', { from: date(pattern.validFrom) })
    const facts = [percent(pattern), t('workingTime.person.perWeek', { hours: formatHoursMinutes(pattern.weekMinutes) }), daysOf(pattern)]
    return (
      <Group key={pattern.id} justify="space-between" wrap="nowrap" align="flex-start" component="li">
        <div>
          <Text fz="sm" fw={600}>
            {span}
          </Text>
          <Text fz="sm" c="dimmed">
            {facts.filter(Boolean).join(' · ')}
          </Text>
          {templateOf(pattern) && (
            <Text fz="sm" c="dimmed">
              {templateOf(pattern)}
            </Text>
          )}
        </div>
        {menuOf(pattern)}
      </Group>
    )
  }
  const list = (title: string, entries: readonly WorktimePatternRead[]) =>
    entries.length > 0 && (
      <Section title={title}>
        <Stack component="ul" gap="sm" m={0} p={0} style={{ listStyle: 'none' }}>
          {entries.map(line)}
        </Stack>
      </Section>
    )

  const deleteBody = (pattern: WorktimePatternRead) => {
    const at = patterns.findIndex((entry) => entry.id === pattern.id)
    if (at < patterns.length - 1) return 'workingTime.person.deleteBody'
    return patterns.length === 1 ? 'workingTime.person.deleteOnlyBody' : 'workingTime.person.deleteFirstBody'
  }

  return (
    <>
      <Grid gutter="md" align="flex-start">
        <Grid.Col span={{ base: 12, lg: 8 }}>
          {current ? (
            <Section
              title={t('workingTime.person.title', { date: date(current.validFrom) })}
              aside={
                <Group gap="xs">
                  {add}
                  {menuOf(current)}
                </Group>
              }
            >
              <Group gap="sm" mb="sm">
                {current.percent !== null && <Badge tone="purple">{percent(current)}</Badge>}
                {templateOf(current) && (
                  <Text fz="sm" c="dimmed">
                    {templateOf(current)}
                  </Text>
                )}
              </Group>
              <PatternWeek pattern={current} fullWeekMinutes={fullWeekMinutes} today={today} />
              {fullWeekMinutes === null && (
                <Text fz="sm" c="dimmed" mt="sm">
                  {t('workingTime.person.noFullTime')}{' '}
                  <Anchor component={Link} to="/administration/business/working-time?list=templates" fz="sm">
                    {t('workingTime.person.toTemplates')}
                  </Anchor>
                </Text>
              )}
            </Section>
          ) : (
            <Section title={t('workingTime.person.untitled')} aside={add}>
              <Text c="dimmed" fz="sm">
                {upcoming.length > 0 ? t('workingTime.person.notYet', { date: date(upcoming[0].validFrom) }) : t('workingTime.person.empty')}
              </Text>
            </Section>
          )}
        </Grid.Col>
        {patterns.length > 0 && (
          <Grid.Col span={{ base: 12, lg: 4 }}>
            <Stack gap="md">
              {current && (
                <Section title={t('workingTime.person.stamping')}>
                  <Text fw={600} fz="sm">
                    {t(current.stamps ? 'workingTime.stamps' : 'workingTime.person.doesNotStamp')}
                  </Text>
                  <Text c="dimmed" fz="sm">
                    {t('workingTime.person.stampsNote')}
                  </Text>
                </Section>
              )}
              {list(t('workingTime.person.upcoming'), upcoming)}
              {list(t('workingTime.person.earlier'), earlier)}
            </Stack>
          </Grid.Col>
        )}
      </Grid>

      {dialog && (
        <PatternDialog
          dealershipId={dealershipId}
          entry={dialog.entry}
          patterns={patterns}
          today={today}
          onClose={() => setDialog(closeOnly(dialog))}
          onReload={reload}
          onSave={save}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t('workingTime.person.deleteTitle')}
          body={t(deleteBody(deleting), { date: date(deleting.validFrom) })}
          actionLabel={t('workingTime.delete')}
          fallbackKey="workingTime.saveError"
          onClose={() => setDeleting(closeOnly(deleting))}
          onReload={reload}
          onConfirm={async () => {
            saved(await api.delete<WorktimePersonPatternsRead>(`${path}/${deleting.id}`, ifMatch))
            setDeleting(closeOnly(deleting))
          }}
        />
      )}
    </>
  )
}
