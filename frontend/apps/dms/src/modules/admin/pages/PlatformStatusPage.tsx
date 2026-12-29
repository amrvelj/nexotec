import { useState } from 'react'
import { Alert, Button, Group, Paper, Select, Skeleton, Stack, Table, Text, TextInput, Textarea, Title } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, FormDialog, PageTitle, PrimaryActionButton, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type {
  BusinessProfileClientCheckRead,
  BusinessProfileClientStatusRead,
  IncidentSeverity,
  StatusIncidentCreate, StatusIncidentList, StatusIncidentRead, WorkerStatusRead } from '../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { languageEndonym } from '../../../i18n/languageEndonyms'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { DateField, TimeField } from '../../../shared/DateField'
import { useMissingFields } from '../../../shared/useMissingFields'
import { formatDateTime } from '../../../shared/format'

const incidentsKey = ['platform-status-incidents']
const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
type Language = (typeof LANGUAGES)[number]
type Texts = Record<Language, string>
const SEVERITIES: IncidentSeverity[] = ['warning', 'blocked']

const emptyTexts = (): Texts => ({ de: '', fr: '', it: '', en: '' })

/** The day and the time an ISO instant shows in its two fields, in the browser's zone. */
interface LocalMoment {
  date: string
  time: string
}

function toLocalMoment(iso: string | null | undefined): LocalMoment {
  if (!iso) return { date: '', time: '' }
  const at = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return {
    date: `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`,
    time: `${pad(at.getHours())}:${pad(at.getMinutes())}`,
  }
}

function fromLocalMoment({ date, time }: LocalMoment): string | null {
  return date && time ? new Date(`${date}T${time}`).toISOString() : null
}

function phase(row: StatusIncidentRead, now: Date): 'current' | 'ended' | 'scheduled' {
  if (new Date(row.startsAt) > now) return 'scheduled'
  if (row.endsAt && new Date(row.endsAt) <= now) return 'ended'
  return 'current'
}

/**
 * Nexotec's own Business Profile client at Google (KAN-776; ADR-195, ADR-196;
 * Anto, 2026-11-20, option C): staff see whether it is interrupted and why —
 * not set up, breaker open, or Google's refusal identifier of the latest call
 * — and how many Betriebe hold a connected location. Those Betriebe see one
 * «interrupted – we are on it» item on their own status page, never the cause.
 */
function BusinessProfileClientPanel() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const queryClient = useQueryClient()
  const statusKey = ['integrations', 'business-profile', 'client-status']
  const status = useQuery({
    queryKey: statusKey,
    queryFn: () => api.get<BusinessProfileClientStatusRead>('/integrations/business-profile/client-status'),
  })
  const [checking, setChecking] = useState(false)
  const [outcome, setOutcome] = useState<BusinessProfileClientCheckRead['outcome'] | null>(null)
  const [checkError, setCheckError] = useState<string | null>(null)
  // «Erneut prüfen» (KAN-776, Anto's decision 1 A): one real request to Google
  // through Nexotec's client; a success clears every Betrieb's item.
  const checkAgain = async () => {
    setChecking(true)
    setOutcome(null)
    setCheckError(null)
    try {
      const result = await api.post<BusinessProfileClientCheckRead>('/integrations/business-profile/client-status/check', {})
      queryClient.setQueryData(statusKey, result.status)
      setOutcome(result.outcome)
    } catch (err) {
      setCheckError(apiRefusalText(t, err, 'statusPage.platform.businessProfile.checkError'))
    } finally {
      setChecking(false)
    }
  }
  const data = status.data
  const causes: string[] = []
  if (data && !data.configured) causes.push(t('statusPage.platform.businessProfile.cause.notConfigured'))
  if (data?.breakerOpen) causes.push(t('statusPage.platform.businessProfile.cause.breakerOpen'))
  if (data?.refusal)
    causes.push(
      t('statusPage.platform.businessProfile.cause.refusal', {
        reason: data.refusal,
        date: data.refusedAt ? formatDateTime(data.refusedAt, locale) : '–',
      })
    )
  return (
    <Paper withBorder radius="md" p="md" aria-label={t('statusPage.platform.businessProfile.title')} role="region">
      <Stack gap="xs">
        <Group justify="space-between" align="flex-start">
          <div>
            <Title order={4}>{t('statusPage.platform.businessProfile.title')}</Title>
            <Text c="dimmed" fz="sm">
              {t('statusPage.platform.businessProfile.subtitle')}
            </Text>
          </div>
          {data && (
            <Group gap="sm" wrap="nowrap">
              <Badge tone={data.interrupted ? 'destructive' : 'success'} dot>
                {t(`statusPage.platform.businessProfile.state.${data.interrupted ? 'interrupted' : 'working'}`)}
              </Badge>
              <Button size="xs" variant="light" loading={checking} onClick={() => void checkAgain()}>
                {t('statusPage.platform.businessProfile.check')}
              </Button>
            </Group>
          )}
        </Group>
        {outcome && (
          <Alert color={outcome === 'answered' ? 'green' : outcome === 'refused' ? 'red' : 'yellow'} role="status">
            {t(`statusPage.platform.businessProfile.outcome.${outcome}`)}
          </Alert>
        )}
        {checkError && (
          <Alert color="red" role="alert">
            {checkError}
          </Alert>
        )}
        {status.isError && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, status.error, 'statusPage.platform.businessProfile.loadError')}
          </Alert>
        )}
        {status.isLoading && <Skeleton height={60} radius="md" />}
        {data && (
          <>
            {causes.map((cause) => (
              <Text key={cause} fz="sm">
                {cause}
              </Text>
            ))}
            <Text fz="sm" c="dimmed">
              {data.lastCallAt
                ? t('statusPage.platform.businessProfile.lastCall', { date: formatDateTime(data.lastCallAt, locale) })
                : t('statusPage.platform.businessProfile.noCall')}
              {' · '}
              {t('statusPage.platform.businessProfile.bound', { count: data.boundDealerships })}
            </Text>
          </>
        )}
      </Stack>
    </Paper>
  )
}

/**
 * Whether the background worker runs in this environment (KAN-1592, ADR-427): it beat within the
 * last five minutes. Without it no event is delivered, no nightly job and no work that falls due at
 * a moment runs here — Render's staging provisions none (ADR-081).
 */
function WorkerStatusPanel() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const status = useQuery({
    queryKey: ['platform', 'worker-status'],
    queryFn: () => api.get<WorkerStatusRead>('/platform/worker-status'),
  })
  const data = status.data
  return (
    <Paper withBorder radius="md" p="md" aria-label={t('statusPage.platform.worker.title')} role="region">
      <Stack gap="xs">
        <Group justify="space-between" align="flex-start">
          <div>
            <Title order={4}>{t('statusPage.platform.worker.title')}</Title>
            <Text c="dimmed" fz="sm">
              {t('statusPage.platform.worker.subtitle')}
            </Text>
          </div>
          {data && (
            <Badge tone={data.running ? 'success' : 'destructive'} dot>
              {t(`statusPage.platform.worker.state.${data.running ? 'running' : 'absent'}`)}
            </Badge>
          )}
        </Group>
        {status.isError && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, status.error, 'statusPage.platform.worker.loadError')}
          </Alert>
        )}
        {status.isLoading && <Skeleton height={40} radius="md" />}
        {data && (
          <Text fz="sm" c="dimmed">
            {data.lastBeatAt
              ? t('statusPage.platform.worker.lastBeat', { date: formatDateTime(data.lastBeatAt, locale) })
              : t('statusPage.platform.worker.neverBeat')}
          </Text>
        )}
      </Stack>
    </Paper>
  )
}

/**
 * Nexotec › Nexotec-Status (KAN-223; D-A-38: «Nexotec status
 * from a platform-maintained status record — no external status-page
 * dependency in v1»). Staff open an incident with its title and text in the
 * four UI languages; a current one shows on every Betrieb's status page until
 * it is ended. An incident is never deleted. Staff only at the API (a second
 * factor in the session to write); its entry is in the «Nexotec» group, platform staff's only (KAN-910, D-A-45).
 */
export function PlatformStatusPage() {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const language = (LANGUAGES as readonly string[]).includes(i18n.language) ? (i18n.language as Language) : 'en'
  useSetBreadcrumb([t('shell.productName'), t('shell.nav.platformStatus')])
  const [editing, setEditing] = useState<StatusIncidentRead | 'new' | null>(null)
  const queryClient = useQueryClient()
  const [endError, setEndError] = useState<string | null>(null)

  const incidents = useQuery({
    queryKey: incidentsKey,
    queryFn: () => api.get<StatusIncidentList>('/platform/status-incidents'),
  })
  const now = new Date()

  const end = async (row: StatusIncidentRead) => {
    setEndError(null)
    try {
      await api.patch<StatusIncidentRead>(
        `/platform/status-incidents/${row.id}`,
        { endsAt: new Date().toISOString() },
        { 'If-Match': String(row.version) }
      )
      await queryClient.invalidateQueries({ queryKey: incidentsKey })
    } catch (err) {
      setEndError(apiRefusalText(t, err, 'statusPage.platform.saveError'))
    }
  }

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <div>
          <PageTitle>{t('shell.nav.platformStatus')}</PageTitle>
          <Text c="dimmed" fz="sm">
            {t('statusPage.platform.subtitle')}
          </Text>
        </div>
        <PrimaryActionButton onClick={() => setEditing('new')}>{t('statusPage.platform.new')}</PrimaryActionButton>
      </Group>
      {(incidents.isError || endError) && (
        <Alert color="red" role="alert">
          {endError ?? apiRefusalText(t, incidents.error, 'statusPage.platform.loadError')}
        </Alert>
      )}
      {incidents.isLoading && <Skeleton height={240} radius="md" />}
      {incidents.data && incidents.data.items.length === 0 && <Text c="dimmed">{t('statusPage.platform.empty')}</Text>}
      {incidents.data && incidents.data.items.length > 0 && (
        <Paper withBorder radius="md">
          <Table striped aria-label={t('shell.nav.platformStatus')}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>{t('statusPage.platform.columns.severity')}</Table.Th>
                <Table.Th>{t('statusPage.platform.columns.title')}</Table.Th>
                <Table.Th>{t('statusPage.platform.columns.from')}</Table.Th>
                <Table.Th>{t('statusPage.platform.columns.to')}</Table.Th>
                <Table.Th>{t('statusPage.platform.columns.state')}</Table.Th>
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {incidents.data.items.map((row) => {
                const rowPhase = phase(row, now)
                return (
                  <Table.Tr key={row.id}>
                    <Table.Td>
                      <Badge tone={row.severity === 'blocked' ? 'destructive' : 'warning'} dot>
                        {t(`statusPage.platform.severity.${row.severity}`)}
                      </Badge>
                    </Table.Td>
                    <Table.Td>{row.title[language]}</Table.Td>
                    <Table.Td>{formatDateTime(row.startsAt, locale)}</Table.Td>
                    <Table.Td>{row.endsAt ? formatDateTime(row.endsAt, locale) : '–'}</Table.Td>
                    <Table.Td>{t(`statusPage.platform.${rowPhase}`)}</Table.Td>
                    <Table.Td>
                      <Group gap="xs" justify="flex-end" wrap="nowrap">
                        <Button size="xs" variant="subtle" onClick={() => setEditing(row)}>
                          {t('statusPage.platform.edit')}
                        </Button>
                        {rowPhase === 'current' && (
                          <Button size="xs" variant="light" color="red" onClick={() => void end(row)}>
                            {t('statusPage.platform.end')}
                          </Button>
                        )}
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
        </Paper>
      )}
      <WorkerStatusPanel />
      <BusinessProfileClientPanel />
      {editing !== null && (
        <IncidentDialog incident={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      )}
    </Stack>
  )
}

function IncidentDialog({ incident, onClose }: { incident: StatusIncidentRead | null; onClose: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [severity, setSeverity] = useState<IncidentSeverity>(incident?.severity ?? 'blocked')
  const [title, setTitle] = useState<Texts>(incident ? { ...incident.title } : emptyTexts())
  const [body, setBody] = useState<Texts>(incident ? { ...incident.body } : emptyTexts())
  const [startsAt, setStartsAt] = useState(() => toLocalMoment(incident?.startsAt ?? new Date().toISOString()))
  const [endsAt, setEndsAt] = useState(() => toLocalMoment(incident?.endsAt))
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-847: the submit is never held back; it says what is missing and sends nothing. Every
  // language needs its title and text; the dialog mounts afresh on each opening.
  const missing = useMissingFields<string>({
    ...Object.fromEntries(
      LANGUAGES.flatMap((language) => {
        const named = { language: languageEndonym(language) }
        return [
          [`title.${language}`, title[language].trim() === '' ? t('statusPage.platform.form.missing.title', named) : undefined],
          [`body.${language}`, body[language].trim() === '' ? t('statusPage.platform.form.missing.body', named) : undefined],
        ]
      }),
    ),
    startsOn: startsAt.date === '' ? t('statusPage.platform.form.missing.startsAt') : undefined,
    startsAt: startsAt.date !== '' && startsAt.time === '' ? t('statusPage.platform.form.missing.startsAt') : undefined,
    // The end is optional as a whole: a day without a time, or the other way round, is not «open».
    endsOn: endsAt.date === '' && endsAt.time !== '' ? t('statusPage.platform.form.missing.endsAt') : undefined,
    endsAt: endsAt.date !== '' && endsAt.time === '' ? t('statusPage.platform.form.missing.endsAt') : undefined,
  })

  return (
    <FormDialog
      opened
      onClose={onClose}
      size="lg"
      title={incident ? t('statusPage.platform.form.editTitle') : t('statusPage.platform.form.createTitle')}
      submitLabel={t('statusPage.platform.form.save')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={async () => {
        if (!missing.guard()) return
        setSubmitting(true)
        setError(null)
        const payload: StatusIncidentCreate = {
          severity,
          title,
          body,
          startsAt: fromLocalMoment(startsAt),
          endsAt: fromLocalMoment(endsAt),
        }
        try {
          if (incident) {
            await api.patch<StatusIncidentRead>(`/platform/status-incidents/${incident.id}`, payload, {
              'If-Match': String(incident.version),
            })
          } else {
            await api.post<StatusIncidentRead>('/platform/status-incidents', payload)
          }
          await queryClient.invalidateQueries({ queryKey: incidentsKey })
          onClose()
        } catch (err) {
          setError(apiRefusalText(t, err, 'statusPage.platform.saveError'))
        } finally {
          setSubmitting(false)
        }
      }}
    >
      <Stack gap="sm">
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
        <Text fz="sm" c="dimmed">
          {t('statusPage.platform.form.allLanguages')}
        </Text>
        <Select
          label={t('statusPage.platform.form.severity')}
          data={SEVERITIES.map((value) => ({ value, label: t(`statusPage.platform.severity.${value}`) }))}
          value={severity}
          onChange={(value) => value && setSeverity(value as IncidentSeverity)}
          allowDeselect={false}
        />
        {LANGUAGES.map((language) => (
          <Stack key={language} gap={4}>
            <TextInput
              label={t('statusPage.platform.form.titleIn', { language: languageEndonym(language) })}
              value={title[language]}
              maxLength={200}
              error={missing.error(`title.${language}`)}
              onChange={(event) => {
                const value = event.currentTarget.value
                setTitle((current) => ({ ...current, [language]: value }))
              }}
            />
            <Textarea
              label={t('statusPage.platform.form.bodyIn', { language: languageEndonym(language) })}
              value={body[language]}
              maxLength={2000}
              error={missing.error(`body.${language}`)}
              autosize
              minRows={2}
              onChange={(event) => {
                const value = event.currentTarget.value
                setBody((current) => ({ ...current, [language]: value }))
              }}
            />
          </Stack>
        ))}
        <Group grow>
          <DateField
            label={t('statusPage.platform.form.startsAt')}
            value={startsAt.date}
            onChange={(date) => setStartsAt((current) => ({ ...current, date }))}
            error={missing.error('startsOn')}
          />
          <TimeField
            label={t('statusPage.platform.form.startsAtTime')}
            value={startsAt.time}
            onChange={(time) => setStartsAt((current) => ({ ...current, time }))}
            error={missing.error('startsAt')}
          />
        </Group>
        <Group grow>
          <DateField
            label={t('statusPage.platform.form.endsAt')}
            value={endsAt.date}
            onChange={(date) => setEndsAt((current) => ({ ...current, date }))}
            error={missing.error('endsOn')}
          />
          <TimeField
            label={t('statusPage.platform.form.endsAtTime')}
            value={endsAt.time}
            onChange={(time) => setEndsAt((current) => ({ ...current, time }))}
            error={missing.error('endsAt')}
          />
        </Group>
      </Stack>
    </FormDialog>
  )
}
