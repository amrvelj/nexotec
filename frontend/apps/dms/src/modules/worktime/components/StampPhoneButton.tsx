import { useEffect, useState } from 'react'
import { Button, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { semantic, slate, white } from '@nexotec/ui-kit'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { wallClock } from '../../../shared/zurichTime'
import { dayText } from '../dayText'
import type { StampButtonProps } from './StampControl'

/** The time now, by the minute: what «Kommen» would write if it were pressed. Only drawn, nothing is asked for it. */
function useNow(): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const look = () => setNow(new Date())
    const timer = window.setTimeout(look, 60_000 - (Date.now() % 60_000))
    // A phone that slept: its timers did too.
    document.addEventListener('visibilitychange', look)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', look)
    }
  }, [now])
  return now
}

/** The stamp on the phone: «Kommen» filled and tall (Z.12), «Gehen» quiet, with since when (Z.13). */
export function StampPhoneButton({ offer, label, sending, onPress }: StampButtonProps) {
  const { t, i18n } = useTranslation()
  const now = wallClock(useNow())
  const come = offer.direction === 'come'
  return (
    <Button
      fullWidth
      h="auto"
      mih={come ? 84 : 64}
      py="sm"
      variant={come ? 'filled' : 'default'}
      aria-label={label}
      loading={sending}
      onClick={onPress}
      vars={() => ({
        root: {
          '--button-bg': come ? semantic.success.ink : white,
          '--button-hover': come ? semantic.success.ink : slate[1],
          '--button-color': come ? white : slate[9],
        },
      })}
    >
      <Stack gap={2} align="center">
        <Text span fz={come ? 24 : 20} fw={600} lh={1.3}>
          {come ? label : t('shell.stamp.go')}
        </Text>
        <Text span fz="sm" c={come ? undefined : 'dimmed'}>
          {come
            ? `${dayText(now.date, toSwissLocale(i18n.language as SupportedLanguage), false)} · ${now.time}`
            : t('shell.stamp.since', { time: offer.since })}
        </Text>
      </Stack>
    </Button>
  )
}
