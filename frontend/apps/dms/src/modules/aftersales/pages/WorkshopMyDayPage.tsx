import { useEffect, useState } from 'react'
import { Alert, CloseButton, Group, Loader, Stack, Text, TextInput, Title, UnstyledButton } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { Clock, Search } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { PhoneShell, radius, semantic } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { MyDayRead, WorkshopJobCardRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { jobTitleOf } from '../jobTitle'
import { JobCard } from '../phone/JobCard'
import { PhoneMenu } from '../phone/PhoneMenu'
import { clockTime, MIN_SEARCH, workshopKeys } from '../phone/workshopTime'
import { usePhoneNotice } from '../phone/PhoneNotice'
import { PhoneToday, StampControl } from '../../worktime'
import { formatDocumentTitle } from '../../../shared/documentTitle'
import { LIVE_QUERY } from '../../../api/queryClient'

/** The search waits this long after the last key: one request per pause in typing. */
const SEARCH_DEBOUNCE_MS = 400

/**
 * P1 «Meine Arbeiten» (KAN-814 part 4b; the slice page, section 4; ruling 42): the technician's
 * start screen on his phone — his running clock, his jobs of today (planned for him, clocked by
 * him today, or where his clock runs), and any other job of a car in the house found by its
 * plate or order number. Under the phone shell, without the sidebar (Anto, 2026-11-30).
 *
 * The screen reads again when it comes back into view and after the technician's own actions, never on a timer, and the search waits
 * for a pause in typing.
 */
export function WorkshopMyDayPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { user } = useAuth()
  const notice = usePhoneNotice()
  const [typed, setTyped] = useState('')
  const [query, setQuery] = useState('')

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(typed.trim()), SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [typed])

  const searching = query.length >= MIN_SEARCH
  const day = useQuery({
    queryKey: workshopKeys.today,
    queryFn: () => api.get<MyDayRead>('/technician/today'),
    ...LIVE_QUERY,
    refetchOnWindowFocus: true,
  })
  const found = useQuery({
    queryKey: workshopKeys.search(query),
    queryFn: () => api.get<WorkshopJobCardRead[]>(`/technician/jobs?q=${encodeURIComponent(query)}`),
    enabled: searching,
    refetchOnWindowFocus: false,
  })

  const open = (card: WorkshopJobCardRead) => navigate(`/workshop/jobs/${card.jobId}`)
  const running = day.data?.runningClock ?? null
  const runningCard = running ? day.data?.jobs.find((card) => card.jobId === running.jobId) : undefined
  const name = user ? [user.firstName, user.lastName].filter(Boolean).join(' ') : ''

  return (
    <PhoneShell title={t('workshop.title')} documentTitle={formatDocumentTitle(t, t('workshop.title'))} actions={<PhoneMenu />} notice={notice}>
      <Stack gap="md">
        {/* KAN-1876 (Z.12): his own «Kommen» / «Gehen» and working time of today, worktime's, above his work. */}
        <StampControl shape="phone" />
        <PhoneToday />
        {name && (
          <Text fw={600} data-testid="workshop-me">
            {name}
          </Text>
        )}
        <TextInput
          aria-label={t('workshop.search.label')}
          placeholder={t('workshop.search.placeholder')}
          leftSection={<Search size={16} aria-hidden />}
          value={typed}
          onChange={(e) => setTyped(e.currentTarget.value)}
          rightSection={typed ? <CloseButton aria-label={t('workshop.search.clear')} onClick={() => setTyped('')} /> : null}
          size="md"
        />
        {running && !searching && (
          <UnstyledButton
            onClick={() => navigate(`/workshop/jobs/${running.jobId}`)}
            data-testid="workshop-running-banner"
            p="md"
            style={{
              borderRadius: radius.md,
              background: semantic.informational.surface,
              border: `1px solid ${semantic.informational.border}`,
              color: semantic.informational.ink,
            }}
          >
            <Group gap="sm" wrap="nowrap" align="flex-start">
              <Clock size={16} aria-hidden style={{ flexShrink: 0, marginTop: 3 }} />
              <Text size="sm">
                {t('workshop.running.banner', {
                  time: clockTime(running.startedAt),
                  subject: [runningCard?.plate ?? running.orderNumber, jobTitleOf(t, running), running.positionText]
                    .filter(Boolean)
                    .join(' · '),
                })}
              </Text>
            </Group>
          </UnstyledButton>
        )}
        {searching ? (
          <Stack gap="sm">
            <Title order={2} size="h5" c="dimmed" tt="uppercase">
              {t('workshop.search.heading')}
            </Title>
            {found.isPending ? (
              <Loader size="sm" />
            ) : found.isError ? (
              <Alert color="red">{t('workshop.search.loadError')}</Alert>
            ) : found.data && found.data.length > 0 ? (
              found.data.map((card) => <JobCard key={card.jobId} card={card} onOpen={() => open(card)} />)
            ) : (
              <Text c="dimmed">{t('workshop.search.none', { query })}</Text>
            )}
          </Stack>
        ) : (
          <Stack gap="sm">
            <Title order={2} size="h5" c="dimmed" tt="uppercase">
              {t('workshop.today.heading')}
            </Title>
            {day.isPending ? (
              <Loader size="sm" />
            ) : day.isError ? (
              <Alert color="red">{t('workshop.today.loadError')}</Alert>
            ) : day.data.jobs.length > 0 ? (
              day.data.jobs.map((card) => <JobCard key={card.jobId} card={card} onOpen={() => open(card)} />)
            ) : (
              <Text c="dimmed">{t('workshop.today.none')}</Text>
            )}
          </Stack>
        )}
      </Stack>
    </PhoneShell>
  )
}
