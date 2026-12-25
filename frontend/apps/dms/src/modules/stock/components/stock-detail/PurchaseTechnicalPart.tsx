import { NumberInput, Paper, Select, SimpleGrid, Stack, Text, TextInput, Title } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { semantic } from '@nexotec/ui-kit'
import type { TakeOverTyres } from '../../../../api/types'
import { MileageField } from '../../../../shared/MileageField'
import { parseMileage } from '../../../../shared/mileage'
import { formatKilometres } from '../../../../utils/format'
import { MAX_KEYS, TAKE_OVER_MAX_KM, TYRES, type PurchaseTechnical } from './usePurchaseTechnical'

/**
 * The part on screen, the board's «Technische Angaben»: «Was sich erst am Fahrzeug selbst ablesen
 * lässt.» — the km (the shared `MileageField`, KAN-950; «bei der Übernahme» on a new car and a trade-in,
 * «heute» on a used one, as the board), the Typenschein-Nr. (only on a car with a configuration; read-only
 * where the configuration may not be changed: a role without the right, or a contract reserving the
 * car), the keys, the tyres and «Zustand bei der Übernahme (freiwillig)».
 */
export function PurchaseTechnicalPart({
  technical,
  hasConfiguration,
  typeApprovalEditable,
  kmToday,
  errors,
}: {
  technical: PurchaseTechnical
  hasConfiguration: boolean
  typeApprovalEditable: boolean
  /** A used car's km is read «heute»; a new car's and a trade-in's «bei der Übernahme». */
  kmToday: boolean
  /** The form's sentences once a press found the field open (`useMissingFields`). */
  errors: { odometerKm?: string; keyCount?: string }
}) {
  const { t } = useTranslation()
  const { earlier, below } = technical
  const kmLabel = t(kmToday ? 'stockDetail.purchase.technical.kmToday' : 'stockDetail.purchase.technical.kmTakeOver')
  const tooHigh = technical.odometerKm === null && parseMileage(technical.km).kind === 'km'
  return (
    <Paper
      withBorder
      radius="lg"
      p="lg"
      data-purchase-part="technical"
      tabIndex={-1}
      role="group"
      aria-label={t('stockDetail.purchase.inPlace.part.technical')}
    >
      <Stack gap="md">
        <Stack gap={2}>
          <Title order={3} size="h4">
            {t('stockDetail.purchase.inPlace.part.technical')}
          </Title>
          <Text c="dimmed" size="sm">
            {t('stockDetail.purchase.technical.intro')}
          </Text>
        </Stack>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Stack gap={4} data-purchase-field="odometerKm">
            <MileageField
              label={kmLabel}
              value={technical.km}
              onChange={technical.setKm}
              // Below is booked and marked, never asked (ruling cc): the field's own confirmation stays off.
              lastKnown={null}
              confirmed={false}
              onConfirmedChange={() => undefined}
              confirmMissing={false}
              error={tooHigh ? t('common.mileage.tooHigh', { limit: formatKilometres(TAKE_OVER_MAX_KM) }) : errors.odometerKm}
              required
            />
            {earlier?.km != null && !below && (
              <Text size="xs" c="dimmed">
                {t('stockDetail.purchase.technical.lastRecorded', { km: formatKilometres(earlier.km) })}
              </Text>
            )}
          </Stack>
          {hasConfiguration && (
            <TextInput
              data-purchase-field="typeApproval"
              label={t('stockDetail.purchase.technical.typeApproval')}
              placeholder={typeApprovalEditable ? t('stockDetail.purchase.technical.typeApprovalPlaceholder') : undefined}
              value={technical.typeApproval}
              onChange={(e) => technical.setTypeApproval(e.currentTarget.value)}
              readOnly={!typeApprovalEditable}
              maxLength={6}
            />
          )}
          <NumberInput
            data-purchase-field="keyCount"
            label={t('stockDetail.purchase.technical.keyCount')}
            value={technical.keyCount}
            onChange={(v) => technical.setKeyCount(typeof v === 'number' ? v : v.trim() === '' ? '' : Number(v))}
            min={0}
            max={MAX_KEYS}
            allowDecimal={false}
            allowNegative={false}
            clampBehavior="none"
            error={errors.keyCount}
            required
          />
          <Select
            data-purchase-field="tyres"
            label={t('stockDetail.purchase.technical.tyres')}
            data={TYRES.map((value) => ({ value, label: t(`stockDetail.tyres.${value}`) }))}
            value={technical.tyres}
            onChange={(v) => v && technical.setTyres(v as TakeOverTyres)}
            allowDeselect={false}
          />
        </SimpleGrid>
        {below && earlier?.km != null && (
          <div
            role="status"
            data-testid="purchase-km-below"
            style={{
              border: `1px solid ${semantic.warning.border}`,
              background: semantic.warning.surface,
              color: semantic.warning.ink,
              borderRadius: 10,
              padding: '10px 12px',
              fontSize: 13,
            }}
          >
            {t(
              earlier.source === 'valuation'
                ? 'stockDetail.purchase.technical.belowValuation'
                : 'stockDetail.purchase.technical.belowRecorded',
              { km: formatKilometres(earlier.km) },
            )}
          </div>
        )}
        <TextInput
          label={t('stockDetail.purchase.technical.condition')}
          placeholder={t('stockDetail.purchase.technical.conditionPlaceholder')}
          value={technical.condition}
          onChange={(e) => technical.setCondition(e.currentTarget.value)}
          maxLength={2000}
        />
      </Stack>
    </Paper>
  )
}
