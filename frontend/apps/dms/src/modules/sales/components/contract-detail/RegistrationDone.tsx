import { Alert, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { formatDateOnly } from '../../../../shared/format'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { pointLabelKey } from './registrationPointLabel'
import { useRegistrationRead } from './useContractRegistration'

/**
 * KAN-1379 (HO-05; FR-S-32): what of the registration is already done on a sale that is cancelled. A
 * cancellation takes nothing back at the Strassenverkehrsamt, so it is listed, in the dialog before
 * it and on the contract after it. Nothing done, nothing shown.
 */
export function RegistrationDone({ contractId }: { contractId: string }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { data: registration, isError } = useRegistrationRead(contractId)
  if (isError) return <Text size="sm">{t('contractDetail.registration.loadFailed')}</Text>
  if (!registration) return null
  const { points, paper, assignedPlate } = registration
  const done = points.filter((point) => point.state === 'done')
  if (done.length === 0 && !assignedPlate) return null
  return (
    <Alert color="yellow" title={t('contractDetail.registration.doneTitle')} data-testid="registration-done">
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {done.map((point) => (
          <Text component="li" size="sm" key={point.code}>
            {point.date
              ? `${t(`contractDetail.registration.date.${point.code}`)} ${formatDateOnly(point.date, locale)}`
              : t(pointLabelKey(point.code, paper))}
          </Text>
        ))}
        {assignedPlate && (
          <Text component="li" size="sm">
            {t('contractDetail.registration.donePlate', { plate: assignedPlate.plate, date: formatDateOnly(assignedPlate.validFrom, locale) })}
          </Text>
        )}
      </ul>
    </Alert>
  )
}
