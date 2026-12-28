import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Group, Loader, Select, Stack, Table } from '@mantine/core'
import { Badge, focusRefusedEntry } from '@nexotec/ui-kit'
import { AlertTriangle, Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly, formatNumber } from '../../../../shared/format'
import type { OdometerSource, VehicleOdometerReadingRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { MileageField } from '../../../../shared/MileageField'
import { lastKnownReading } from '../../../../shared/mileage'
import { useMileageCheck } from '../../../../shared/useMileageCheck'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { DateField } from '../../../../shared/DateField'

interface OdometerTabProps {
  readings: VehicleOdometerReadingRead[]
  loading: boolean
  /** Absent for a role that may not write the vehicle: the readings without the form (KAN-1649). */
  onAdd?: (value: number, readingDate: string, source: OdometerSource) => Promise<void>
  /** KAN-468 — the header's «record …» action asks for the form: the first
   * input takes the focus, then the request is handed back. */
  focusRequested?: boolean
  onFocusHandled?: () => void
}

const SOURCES: OdometerSource[] = ['service_visit', 'sale', 'valuation', 'manual', 'import']

/**
 * Amended FR-V-07: a decreasing reading is accepted AND FLAGGED, never
 * rejected and never hidden — the flag is visible on the reading itself,
 * with no toggle to hide it, matching the response boundary the backend
 * already guarantees (GET .../odometer-readings has no filter parameter
 * that could exclude one). KAN-950 (Anto, 2026-12-03): the reading is typed
 * into the shared `MileageField` — a «-» or a decimal refused there, a value
 * below the car's current reading sent only once confirmed.
 */
export function OdometerTab({ readings, loading, onAdd, focusRequested = false, onFocusHandled }: OdometerTabProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [value, setValue] = useState('')
  const mileage = useMileageCheck(value, setValue, lastKnownReading(readings))
  const valueInput = useRef<HTMLInputElement>(null)
  const formRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!focusRequested) return
    valueInput.current?.focus()
    onFocusHandled?.()
  }, [focusRequested, onFocusHandled])
  const [date, setDate] = useState('')
  const [source, setSource] = useState<OdometerSource>('manual')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-868: «Erfassen» says what is missing beside the field and sends nothing.
  const missing = useMissingFields({
    value: mileage.empty ? t('vehicleDetail.odometer.missing.value') : undefined,
    date: date ? undefined : t('vehicleDetail.odometer.missing.date'),
  })

  // KAN-269 (ADR-035): a failed save says so and keeps what was typed, so
  // the retry — under the same Idempotency-Key — is one click away.
  const submit = async () => {
    if (!onAdd) return
    if (focusRefusedEntry(formRef.current)) return
    const complete = missing.guard()
    const taken = mileage.guard()
    const km = mileage.km
    if (!complete || !taken || km === null) return
    setSubmitting(true)
    setError(null)
    try {
      await onAdd(km, date, source)
      setValue('')
      setDate('')
      missing.reset()
      mileage.reset()
    } catch (err) {
      setError(apiRefusalText(t, err, 'vehicleDetail.odometer.saveError'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Stack gap="md">
      {onAdd && (
        <Group ref={formRef} align="flex-end">
          <MileageField ref={valueInput} label={t('vehicleDetail.odometer.value')} {...mileage.field} error={missing.error('value')} />
          <DateField label={t('vehicleDetail.odometer.date')} value={date} onChange={setDate} error={missing.error('date')} />
          <Select
            label={t('vehicleDetail.odometer.source')}
            data={SOURCES.map((s) => ({ value: s, label: t(`vehicleDetail.odometer.sourceLabel.${s}`) }))}
            value={source}
            onChange={(v) => setSource((v as OdometerSource) ?? 'manual')}
          />
          <Button leftSection={<Plus size={14} />} onClick={() => void submit()} loading={submitting}>
            {t('vehicleDetail.odometer.record')}
          </Button>
        </Group>
      )}

      {error && (
        <Alert color="red" role="alert">
          {error}
        </Alert>
      )}

      {loading ? (
        <Loader size="sm" />
      ) : (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('vehicleDetail.odometer.value')}</Table.Th>
              <Table.Th>{t('vehicleDetail.odometer.date')}</Table.Th>
              <Table.Th>{t('vehicleDetail.odometer.source')}</Table.Th>
              <Table.Th></Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {readings.length === 0 && (
              <Table.Tr>
                <Table.Td colSpan={4} style={{ fontStyle: 'italic', color: 'var(--mantine-color-gray-5)' }}>
                  {t('vehicleDetail.odometer.none')}
                </Table.Td>
              </Table.Tr>
            )}
            {readings.map((r) => (
              <Table.Tr key={r.id}>
                <Table.Td>{formatNumber(r.value)}</Table.Td>
                <Table.Td>{formatDateOnly(r.readingDate, locale)}</Table.Td>
                <Table.Td>{t(`vehicleDetail.odometer.sourceLabel.${r.source}`)}</Table.Td>
                <Table.Td>
                  {r.implausible && (
                    // KAN-947: the kit's warning pill, as every other status.
                    <Badge tone="warning" icon={<AlertTriangle size={14} />}>
                      {t('vehicleDetail.odometer.implausible')}
                    </Badge>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      {readings.some((r) => r.implausible) && (
        <Alert color="yellow" icon={<AlertTriangle size={16} />}>
          {t('vehicleDetail.odometer.implausibleNotice')}
        </Alert>
      )}
    </Stack>
  )
}
