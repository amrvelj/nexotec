import { useState } from 'react'
import { Button, Stack } from '@mantine/core'
import { useQueryClient } from '@tanstack/react-query'
import { LayoutDashboard } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { PhoneShell } from '@nexotec/ui-kit'
import { isPlatformStaff } from '../../../auth/administrationAccess'
import { useAuth } from '../../../auth/AuthContext'
import { useCanWrite } from '../../../auth/useCanWrite'
import { closeOnly } from '../../../shared/closeOnly'
import { formatDocumentTitle } from '../../../shared/documentTitle'
import { PhoneShellMenu } from '../../../shared/PhoneShellMenu'
import { MY_TIME_PATH, useOpenAllAreas, usePhoneHome } from '../../../shared/PhoneStart'
import { ScreenRefusal } from '../../../shared/routes/ScreenRefusal'
import { useSessionNotice } from '../../../shared/sessionDuties'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { worktimeKey } from '../absenceQueries'
import { readDay } from '../days'
import { AbsenceDetail } from '../components/AbsenceDetail'
import { AbsenceDialog, type AbsenceAsk } from '../components/AbsenceDialog'
import { PhoneDay } from '../components/PhoneDay'
import { PhoneAbsences } from '../components/PhoneAbsences'
import { PhoneToday } from '../components/PhoneToday'
import { SickReportDialog } from '../components/SickReportDialog'
import { StampControl } from '../components/StampControl'
import { StampMissing } from '../components/StampMissing'

/**
 * «Meine Zeit» on the phone (KAN-1873; Z.13) at `/my-time`, everybody's and behind no module: their own
 * stamp and today (KAN-1876), their absences, asking for one and reporting sick. `/time` leads here in a phone's window, so a notification's
 * `?absence=<id>` and `?day=` open here too. It is the first screen of everybody on
 * a phone but the workshop's, for whom back is «Meine Arbeiten»: there its menu has «Alle Bereiche» in place of a way back.
 */
export function PhoneTimePage() {
  const { t } = useTranslation()
  const { user, activeDealership } = useAuth()
  const navigate = useNavigate()
  const home = usePhoneHome()
  const openAllAreas = useOpenAllAreas()
  const isHome = home === MY_TIME_PATH
  const notice = useSessionNotice()
  const title = t('worktime.tabs.mine')
  return (
    <PhoneShell
      title={title}
      documentTitle={formatDocumentTitle(t, title)}
      back={isHome ? undefined : { label: t('worktime.phone.back'), onClick: () => navigate(home) }}
      actions={<PhoneShellMenu entries={isHome ? [{ label: t('shell.phoneMenu.allAreas'), icon: LayoutDashboard, onSelect: openAllAreas }] : []} />}
      notice={notice}
    >
      {isPlatformStaff(user) ? (
        <ScreenRefusal title={title} body={t('worktime.notForStaff')} testId="time-refusal" />
      ) : (
        user && activeDealership && <MyTime dealershipId={activeDealership.id} userId={user.id} />
      )}
    </PhoneShell>
  )
}

function MyTime({ dealershipId, userId }: { dealershipId: string; userId: string }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const canAsk = useCanWrite('own_time')
  const [open, setOpen] = useState<AbsenceAsk | { kind: 'sick' } | null>(null)
  const absenceId = searchParams.get('absence')
  const day = readDay(searchParams.get('day'))
  const refresh = () => void queryClient.invalidateQueries({ queryKey: worktimeKey(dealershipId) })
  const dialog = {
    dealershipId,
    onClose: () => setOpen(closeOnly(open)),
    onReload: () => {
      setOpen(null)
      refresh()
    },
    onSaved: () => {
      setOpen(closeOnly(open))
      refresh()
    },
  }

  return (
    <Stack gap="md">
      <StampControl shape="phone" />
      <StampMissing opened={day} onOpen={(missing) => patchUrl({ day: missing })} />
      {day && <PhoneDay key={day} dealershipId={dealershipId} userId={userId} day={day} />}
      <PhoneToday full />
      <PhoneAbsences dealershipId={dealershipId} userId={userId} />
      {canAsk && (
        <Stack gap="sm">
          <Button size="lg" fullWidth onClick={() => setOpen({ kind: 'request' })}>
            {t('worktime.request')}
          </Button>
          <Button variant="default" size="lg" fullWidth onClick={() => setOpen({ kind: 'sick' })}>
            {t('worktime.sick.report')}
          </Button>
        </Stack>
      )}
      {open?.kind === 'sick' && <SickReportDialog {...dialog} userId={userId} />}
      {open && open.kind !== 'sick' && <AbsenceDialog {...dialog} ask={open} />}
      {absenceId && !open && (
        <AbsenceDetail key={absenceId} dealershipId={dealershipId} absenceId={absenceId} onClose={() => patchUrl({ absence: null })} />
      )}
    </Stack>
  )
}
