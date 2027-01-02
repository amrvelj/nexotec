import { useState } from 'react'
import { Button, Group, Stack } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Navigate, useLocation } from 'react-router-dom'
import { DetailTabs, PageTitle, PrimaryActionButton, useSetBreadcrumb } from '@nexotec/ui-kit'
import { LIVE_QUERY } from '../../../api/queryClient'
import { isPlatformStaff } from '../../../auth/administrationAccess'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { closeOnly } from '../../../shared/closeOnly'
import { zurichToday } from '../../../shared/zurichTime'
import { isPhoneWindow, MY_TIME_PATH } from '../../../shared/PhoneStart'
import { ScreenRefusal } from '../../../shared/routes/ScreenRefusal'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { AbsenceDetail } from '../components/AbsenceDetail'
import { AbsenceDialog, type AbsenceAsk } from '../components/AbsenceDialog'
import { MyAbsences } from '../components/MyAbsences'
import { TodayBar } from '../components/TodayBar'
import { WeekTable } from '../components/WeekTable'
import { peopleILeadQuery, worktimeKey } from '../absenceQueries'
import { personDaysQuery, TODAY_READ_AGAIN_MS } from '../dayQueries'
import { readDay } from '../days'

/**
 * «Zeit» (KAN-1873; PRD Time & Absence, Z.04) at `/time`, everybody's: their own absences, and entering
 * one for a person they lead; their days (KAN-1876). `?absence=<id>` opens one, `?day=YYYY-MM-DD` a day in its week,
 * where a notification leads. A tab appears when
 * its screen is built. In a phone's window the same address opens the phone's page, `?absence=` included.
 */
export function TimePage() {
  const { t } = useTranslation()
  const { user, activeDealership } = useAuth()
  const { search } = useLocation()
  useSetBreadcrumb([t('shell.nav.time')])
  // The API has no time of a Nexotec account (404): no person of a Betrieb.
  if (isPlatformStaff(user)) return <ScreenRefusal title={t('shell.nav.time')} body={t('worktime.notForStaff')} testId="time-refusal" />
  if (isPhoneWindow()) return <Navigate to={{ pathname: MY_TIME_PATH, search }} replace />
  if (!user || !activeDealership) return null
  return <Time dealershipId={activeDealership.id} userId={user.id} />
}

function Time({ dealershipId, userId }: { dealershipId: string; userId: string }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const canAsk = useCanWrite('own_time')
  const canLead = useCanWrite('team_time')
  const led = useQuery({ ...peopleILeadQuery(dealershipId), enabled: canLead })
  const people = led.data?.items ?? []
  const [asking, setAsking] = useState<AbsenceAsk | null>(null)
  const absenceId = searchParams.get('absence')
  // The day a notification leads to; an arrow leaves it for the week or month at `from`.
  const opened = readDay(searchParams.get('day'))
  const now = zurichToday()
  const today = useQuery({ ...personDaysQuery(dealershipId, userId, now, now, { poll: true }), ...LIVE_QUERY, refetchInterval: TODAY_READ_AGAIN_MS })
  const todayRead = today.data?.items[0]
  const refresh = () => void queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })

  return (
    <Stack gap="md">
      <Group justify="space-between" align="center">
        <PageTitle>{t('shell.nav.time')}</PageTitle>
        <Group gap="sm">
          {canLead && people.length > 0 && (
            <Button variant="default" onClick={() => setAsking({ kind: 'enter', people })}>
              {t('worktime.enterForSomebody')}
            </Button>
          )}
          {canAsk && <PrimaryActionButton onClick={() => setAsking({ kind: 'request' })}>{t('worktime.request')}</PrimaryActionButton>}
        </Group>
      </Group>
      <DetailTabs tabs={[{ id: 'mine', label: t('worktime.tabs.mine') }]} activeTab="mine" onTabChange={() => patchUrl({ tab: null })} />
      {todayRead && (todayRead.stamps || todayRead.presences.length > 0) && <TodayBar dealershipId={dealershipId} userId={userId} day={todayRead} readAt={new Date(today.dataUpdatedAt)} />}
      <WeekTable
        dealershipId={dealershipId}
        userId={userId}
        view={searchParams.get('view') === 'month' ? 'month' : 'week'}
        anchor={opened ?? readDay(searchParams.get('from')) ?? now}
        opened={opened}
        today={todayRead}
        onView={(view) => patchUrl({ view: view === 'month' ? view : null })}
        onMove={(from) => patchUrl({ from, day: null })}
      />
      <MyAbsences dealershipId={dealershipId} userId={userId} />

      {asking && (
        <AbsenceDialog
          dealershipId={dealershipId}
          ask={asking}
          onClose={() => setAsking(closeOnly(asking))}
          onReload={() => {
            setAsking(null)
            refresh()
          }}
          onSaved={(absence) => {
            setAsking(closeOnly(asking))
            refresh()
            // Somebody else's is not in the list below: what was entered is shown.
            if (absence.userId !== userId) patchUrl({ absence: absence.id })
          }}
        />
      )}
      {absenceId && !asking && (
        <AbsenceDetail key={absenceId} dealershipId={dealershipId} absenceId={absenceId} onClose={() => patchUrl({ absence: null })} />
      )}
    </Stack>
  )
}
