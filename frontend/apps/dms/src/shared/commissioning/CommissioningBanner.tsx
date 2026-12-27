import { Button } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { EnvironmentNotice } from '@nexotec/ui-kit'
import { administrationTabPath, ALL_DEALERSHIPS_TAB, DEALERSHIPS_MENU } from '../administrationMenus'
import { useCommissioning, type ChosenBetrieb } from './useCommissioning'

/**
 * KAN-914 criterion 13 — on every screen while a Nexotec employee has a Betrieb open: which one, and
 * «Beenden», in the shell's one notice slot (ADR-084). It cannot be closed. Ending leads back to the list
 * the Betrieb was opened from.
 */
export function CommissioningBanner({ betrieb }: { betrieb: ChosenBetrieb }) {
  const { t } = useTranslation()
  const { end } = useCommissioning()
  const navigate = useNavigate()
  const leave = () => {
    navigate(administrationTabPath(DEALERSHIPS_MENU, ALL_DEALERSHIPS_TAB))
    end()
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
