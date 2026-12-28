import { startTransition } from 'react'
import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router-dom'
import { EnvironmentNotice } from '@nexotec/ui-kit'
import { administrationTabPath, ALL_DEALERSHIPS_TAB, DEALERSHIPS_MENU } from '../administrationMenus'
import { isOfferedWhileOpen } from './addressesWhileOpen'
import { useCommissioning, type ChosenBetrieb } from './useCommissioning'

/**
 * KAN-914 criterion 13 — on every screen while a Nexotec employee has a Betrieb open: which one, and
 * «Beenden», in the shell's one notice slot (ADR-084). It cannot be closed. Ending leads back to the list
 * the Betrieb was opened from; from an address refused meanwhile, to that address.
 */
export function CommissioningBanner({ betrieb }: { betrieb: ChosenBetrieb }) {
  const { t } = useTranslation()
  const { end } = useCommissioning()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const leave = () => {
    // Over the page that refuses an address, «Beenden» opens that address, as the page says (KAN-1706).
    if (!isOfferedWhileOpen(pathname)) return end()
    // One step for both: the router changes the page in a transition. Ended before it, the page being left would be
    // drawn once more as Nexotec's own, and one that leads on from there would arrive after the list.
    startTransition(() => {
      navigate(administrationTabPath(DEALERSHIPS_MENU, ALL_DEALERSHIPS_TAB))
      end()
    })
  }
  return (
    <EnvironmentNotice
      action={
        <Button size="compact-xs" variant="white" color="dark" onClick={leave}>
          {t('shell.commissioning.end')}
        </Button>
      }
    >
      {t('shell.commissioning.banner', { name: betrieb.name })}
    </EnvironmentNotice>
  )
}
