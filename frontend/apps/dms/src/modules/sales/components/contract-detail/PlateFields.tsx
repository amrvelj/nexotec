import { Alert, Select, Stack, Text, TextInput } from '@mantine/core'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { ApiError } from '../../../../api/client'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { formatDateOnly } from '../../../../shared/format'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { CANTON_CODES, holdersOf, type PlateHolder } from '../../../vehicle'

/** A plate as it is typed: the canton picked, the number as entered. */
export interface TypedPlate {
  canton: string
  number: string
}

/** The canton and the number, as Vehicle 360 asks for them. No Wechselschild here: Vehicles keeps those. */
export function PlateFields({
  value,
  onChange,
  required,
  disabled,
  errors,
}: {
  value: TypedPlate
  onChange: (value: TypedPlate) => void
  required?: boolean
  disabled?: boolean
  errors: { canton?: string; number?: string }
}) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  return (
    <>
      <Select
        label={t('vehicleDetail.plates.canton')}
        data={CANTON_CODES}
        value={value.canton || null}
        onChange={(canton) => onChange({ ...value, canton: canton ?? '' })}
        searchable
        clearable={!required}
        required={required}
        disabled={disabled}
        error={errors.canton}
      />
      <TextInput
        {...hint(t('vehicleDetail.plates.number'), t('contractDetail.plate.wechselschildHint'))}
        placeholder="123456"
        value={value.number}
        onChange={(e) => onChange({ ...value, number: e.currentTarget.value })}
        required={required}
        disabled={disabled}
        error={errors.number}
      />
    </>
  )
}

/** What the user is asked when the plate is on another car of the group (FR-V-14), as Vehicle 360 does.
 * The buttons are the caller's. */
export function PlateMoveQuestion({ plate, holders, children }: { plate: string; holders: PlateHolder[]; children?: React.ReactNode }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  return (
    <Alert color="yellow" role="status" title={t('vehicleDetail.plates.onOtherVehicleTitle')}>
      <Stack gap="xs">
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
        <Text size="sm">{t('vehicleDetail.plates.moveQuestion')}</Text>
        <Text size="sm">{t('contractDetail.plate.moveIsFinal')}</Text>
        {children}
      </Stack>
    </Alert>
  )
}

/** The answer «move it»: exactly the assignments the user was shown, at their versions. */
export function movesOf(holders: PlateHolder[]): { plateId: string; version: number }[] {
  return holders.map((holder) => ({ plateId: holder.plateId, version: holder.version }))
}

/** A refusal in the user's words. The day a plate starts is the sale's here, not a field beside it, so
 * the register's advice to pick a later «Gültig ab» would lead nowhere. A plate on another car that is
 * no question here (who registers was changed) is ended at that car, so the text names it. */
export function plateRefusalText(t: TFunction, err: unknown, fallbackKey: string): string {
  const holders = holdersOf(err)
  if (holders?.length) {
    return t('contractDetail.plate.endThere', { vehicle: holders.map((holder) => holder.vehicleNumber ?? holder.vin ?? '').join(', ') })
  }
  return err instanceof ApiError && err.details?.reason === 'plate_move_before_start'
    ? t('contractDetail.plate.moveBeforeStart')
    : apiRefusalText(t, err, fallbackKey)
}
