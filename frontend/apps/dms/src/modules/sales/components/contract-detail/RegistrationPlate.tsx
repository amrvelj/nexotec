import { useEffect, useState } from 'react'
import { Button, Group, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { SalesContractRegistrationPointRead, SalesContractRegistrationRead } from '../../../../api/types'
import { formatDateOnly } from '../../../../shared/format'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { PlateFields, type TypedPlate } from './PlateFields'

/**
 * KAN-1379 (HO-05; H-8): the plate being typed at «Kontrollschilder». `body` is what every save of the
 * point carries, so a tick never leaves a typed plate behind; an empty number clears it.
 */
export function usePlateDraft(point: SalesContractRegistrationPointRead) {
  const { t } = useTranslation()
  const savedCanton = point.canton ?? ''
  const savedNumber = point.plate ? point.plate.slice(savedCanton.length).trim() : ''
  const [typed, setTyped] = useState<TypedPlate>({ canton: savedCanton, number: savedNumber })
  useEffect(() => setTyped({ canton: savedCanton, number: savedNumber }), [savedCanton, savedNumber])
  const number = typed.number.replace(/\s/g, '')
  const { canton } = typed
  const missing = useMissingFields({
    canton: number && !canton ? t('contractDetail.requestInvoice.missing.canton') : undefined,
    number: !number && canton && !savedNumber ? t('contractDetail.requestInvoice.missing.plate') : undefined,
  })
  return {
    typed,
    setTyped,
    missing,
    dirty: number !== savedNumber || (canton !== savedCanton && (number !== '' || savedNumber === '')),
    body: number ? { plate: number, canton } : { plate: null, canton: null },
  }
}

/** From which day this contract gave the car the plate, or what that waits for. */
export function usePlateState(
  point: SalesContractRegistrationPointRead,
  { mode, assignedPlate }: Pick<SalesContractRegistrationRead, 'mode' | 'assignedPlate'>,
): string | null {
  const { t, i18n } = useTranslation()
  if (!point.plate) return null
  if (assignedPlate?.plate === point.plate) {
    const date = formatDateOnly(assignedPlate.validFrom, toSwissLocale(i18n.language as SupportedLanguage))
    return t('contractDetail.registration.plateFrom', { date })
  }
  return t(mode === 'buyer' ? 'contractDetail.registration.plateWaitsForInvoice' : 'contractDetail.registration.plateWaits')
}

/** The plate's fields with their own «Speichern». */
export function RegistrationPlate({
  draft,
  label,
  state,
  saving,
  noChanges,
  onEdited,
  onSave,
}: {
  draft: ReturnType<typeof usePlateDraft>
  /** The point's name, for the button's accessible name. */
  label: string
  state: string | null
  saving: boolean
  noChanges: boolean
  onEdited: () => void
  onSave: () => void
}) {
  const { t } = useTranslation()
  return (
    <>
      <Group align="flex-end" gap="md">
        <PlateFields
          value={draft.typed}
          onChange={(typed) => {
            onEdited()
            draft.setTyped(typed)
          }}
          errors={{ canton: draft.missing.error('canton'), number: draft.missing.error('number') }}
        />
        <Button variant="default" loading={saving} aria-label={t('contractDetail.registration.saveFor', { point: label })} onClick={onSave}>
          {t('common.save')}
        </Button>
        {noChanges && (
          <Text c="dimmed" fz="sm" role="status">
            {t('common.noChanges')}
          </Text>
        )}
      </Group>
      {state && (
        <Text size="sm" c="dimmed">
          {state}
        </Text>
      )}
    </>
  )
}
