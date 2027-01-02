import { Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { REASON_LENGTH } from '../presenceForm'

export interface ReasonFieldProps {
  value: string
  onChange: (value: string) => void
  needed: boolean
  error: string | undefined
}

/** Why a time was written by hand. Whether it is asked for is the server's `may`. */
export function ReasonField({ value, onChange, needed, error }: ReasonFieldProps) {
  const { t } = useTranslation()
  return (
    <Textarea
      label={t(needed ? 'worktime.reason' : 'worktime.days.reasonOptional')}
      required={needed}
      autosize
      minRows={2}
      maxLength={REASON_LENGTH}
      value={value}
      onChange={(event) => onChange(event.currentTarget.value)}
      error={error}
    />
  )
}
