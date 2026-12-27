import { TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/** The server's limit of a stated reason. */
const MAX_LENGTH = 500

/**
 * KAN-914 criterion 18 (D-A-53): once a Betrieb is active, a Nexotec employee says why they change its
 * identity, VAT, fiscal defaults, a bank account or the account a location's invoices name; the Betriebs-Admin
 * reads it in «Änderungen durch Nexotec». Shown only where `useAdministeredDealership().needsReason` — a dealer is never asked.
 */
export function StaffReasonField({ value, onChange, error }: { value: string; onChange: (value: string) => void; error?: string }) {
  const { t } = useTranslation()
  return (
    <TextInput
      label={t('business.staffReason.label')}
      description={t('business.staffReason.hint')}
      value={value}
      onChange={(e) => onChange(e.currentTarget.value)}
      error={error}
      maxLength={MAX_LENGTH}
      // Not `required`: the browser's own bubble would answer before the sentence in the user's language.
      withAsterisk
      aria-required
    />
  )
}
