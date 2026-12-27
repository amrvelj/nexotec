import type { ReactNode } from 'react'
import { Button, Group } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import { useSetBreadcrumb } from '@nexotec/ui-kit'
import { ADMINISTRATION_MENUS } from '../administrationMenus'
import { ScreenRefusal } from '../routes/ScreenRefusal'
import { isOfferedWhileOpen } from './addressesWhileOpen'
import { useCommissioning, type ChosenBetrieb } from './useCommissioning'

/**
 * KAN-1706 — while a Nexotec employee has a customer's Betrieb open, a typed address or a bookmark outside its
 * Verwaltung would show Nexotec's own data under that Betrieb's banner. It says so instead, with «Beenden», which
 * opens the same address, and the way back. Presentation only: the session is Nexotec's all the while (D-A-52).
 * `frame`: the shell the page stands in, where the screens bring their own (the phone's).
 */
export function CommissioningBounds({ children, frame }: { children: ReactNode; frame?: (page: ReactNode) => ReactNode }) {
  const { chosen, end } = useCommissioning()
  const { pathname } = useLocation()
  if (!chosen || isOfferedWhileOpen(pathname)) return <>{children}</>
  const page = <NotHere betrieb={chosen} onEnd={end} />
  return <>{frame ? frame(page) : page}</>
}

function NotHere({ betrieb, onEnd }: { betrieb: ChosenBetrieb; onEnd: () => void }) {
  const { t } = useTranslation()
  const title = t('shell.commissioning.notHere.title')
  const end = t('shell.commissioning.end')
  useSetBreadcrumb([title])
  return (
    <ScreenRefusal
      title={title}
      body={t('shell.commissioning.notHere.body', { name: betrieb.name, end })}
      actions={
        <Group justify="center" gap="sm">
          <Button component={Link} to={ADMINISTRATION_MENUS[0].path}>
            {t('shell.commissioning.notHere.toAdministration')}
          </Button>
          <Button variant="default" onClick={onEnd}>
            {end}
          </Button>
        </Group>
      }
      testId="commissioning-refusal"
    />
  )
}
