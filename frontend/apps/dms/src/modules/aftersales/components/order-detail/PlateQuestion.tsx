import { Alert, Radio, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly } from '../../../../shared/format'
import type { usePlateAnswer } from './usePlateAnswer'
import { NEW_CAR, WECHSELSCHILD, knownCar } from './usePlateAnswer'

/**
 * KAN-942 (Anto, 2026-12-24): the plate is on another car — is it this car, a new one, or a Wechselschild?
 * In «VIN eintragen», «Fahrzeug ist da» and «Neuer Auftrag» (its own `title`). No answer is preselected: each one changes a record. A
 * Wechselschild is two cars at most, so it is offered while one car carries the plate.
 */
export function PlateQuestion({
  plate,
  title,
  question,
}: {
  plate: string
  title?: string
  question: Pick<ReturnType<typeof usePlateAnswer>, 'holders' | 'answer' | 'unanswered' | 'choose'>
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { holders, answer, unanswered, choose } = question
  if (holders === null) return null
  return (
    <Alert color="yellow" title={title ?? t('vehicleDetail.plates.onOtherVehicleTitle')} data-testid="plate-question">
      <Stack gap="sm">
        {holders.map((holder) => (
          <Text size="sm" key={holder.plateId}>
            {t('vehicleDetail.plates.onOtherVehicle', {
              plate,
              vehicle: holder.vehicleNumber ?? '',
              vin: holder.vin ?? '',
              since: formatDateOnly(holder.validFrom, locale),
            })}
          </Text>
        ))}
        <Radio.Group
          label={t('serviceOrders.plateQuestion.label')}
          value={answer}
          onChange={choose}
          error={unanswered ? t('serviceOrders.plateQuestion.missing') : undefined}
          required
        >
          <Stack gap="xs" mt="xs" mb="xs">
            {holders.map((holder) => (
              <Radio
                key={holder.plateId}
                value={knownCar(holder)}
                label={
                  holders.length === 1
                    ? t('serviceOrders.plateQuestion.known')
                    : t('serviceOrders.plateQuestion.knownNamed', { vehicle: holder.vehicleNumber ?? '' })
                }
                description={t('serviceOrders.plateQuestion.knownHint', { vin: holder.vin ?? '' })}
              />
            ))}
            <Radio
              value={NEW_CAR}
              label={t('serviceOrders.plateQuestion.new')}
              description={t('serviceOrders.plateQuestion.newHint')}
            />
            {holders.length === 1 && (
              <Radio
                value={WECHSELSCHILD}
                label={t('vehicleDetail.plates.wechselschild')}
                description={t('serviceOrders.plateQuestion.wechselschildHint')}
              />
            )}
          </Stack>
        </Radio.Group>
      </Stack>
    </Alert>
  )
}
