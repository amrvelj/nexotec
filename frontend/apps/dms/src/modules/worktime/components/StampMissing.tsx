import { Button, Stack } from '@mantine/core'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { useMyStamp } from '../myStamp'
import { dayText } from '../dayText'

/** On the phone, which has no week: the days whose «Gehen» is missing, each of which opens with what gives it. Put
 * off at «Kommen» («Später»), it is found here and not only asked at the next one. */
export function StampMissing({ opened, onOpen }: { opened: string | null; onOpen: (day: string) => void }) {
  const { t, i18n } = useTranslation()
  const { state } = useMyStamp()
  const days = (state?.missing ?? []).map((missing) => missing.day).filter((day) => day !== opened)
  if (days.length === 0) return null
  return (
    <Stack gap="xs">
      {days.map((day) => (
        <Button key={day} variant="default" size="md" fullWidth leftSection={<TriangleAlert size={16} aria-hidden />} onClick={() => onOpen(day)}>
          {t('worktime.phone.endMissing', { day: dayText(day, toSwissLocale(i18n.language as SupportedLanguage)) })}
        </Button>
      ))}
    </Stack>
  )
}
