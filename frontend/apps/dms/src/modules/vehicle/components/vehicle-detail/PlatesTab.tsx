import { Button, Group, Loader, Stack, Table } from '@mantine/core'
import { Badge } from '@nexotec/ui-kit'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly, todayLocalIsoDate } from '../../../../shared/format'
import type { VehiclePlateRead } from '../../../../api/types'

interface PlatesTabProps {
  plates: VehiclePlateRead[]
  loading: boolean
  /** KAN-467 — opens «Kontrollschild erfassen». Absent, as `onEnd`, for a role that may not
   * write the vehicle: the history alone (KAN-1649). */
  onRecord?: () => void
  /** KAN-467 — «beenden» on a current assignment. */
  onEnd?: (plate: VehiclePlateRead) => void
}

/** FR-V-16 Plates tab — this vehicle's own Kontrollschild history in the
 * group's register (KAN-467). A Wechselschild pair (shared plateGroupId) is
 * shown as a normal pair of rows, not flagged — the overlap is expected
 * (ADR-039). «Kontrollschild erfassen» records one; «beenden» ends a current
 * one (the row stays). A plate the workshop typed before the car's VIN says so
 * (KAN-942): it was taken over unverified. A plate typed wrong on a contract and
 * corrected there stays in the history as what it was: never valid (KAN-1379).
 */
export function PlatesTab({ plates, loading, onRecord, onEnd }: PlatesTabProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  if (loading) return <Loader size="sm" />
  const today = todayLocalIsoDate()
  const voided = (plate: VehiclePlateRead) => plate.validTo !== null && plate.validTo < plate.validFrom
  const until = (plate: VehiclePlateRead) => {
    if (plate.validTo === null) return <em>{t('vehicleDetail.plates.current')}</em>
    if (voided(plate)) return <em>{t('vehicleDetail.plates.voided')}</em>
    return formatDateOnly(plate.validTo, locale)
  }

  return (
    <Stack gap="md">
    {onRecord && (
      <Group>
        <Button leftSection={<Plus size={14} />} onClick={onRecord}>
          {t('vehicleDetail.header.recordPlate')}
        </Button>
      </Group>
    )}
    <Table>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{t('vehicleDetail.plates.plate')}</Table.Th>
          <Table.Th>{t('vehicleDetail.plates.canton')}</Table.Th>
          <Table.Th>{t('vehicleDetail.plates.validFrom')}</Table.Th>
          <Table.Th>{t('vehicleDetail.plates.validTo')}</Table.Th>
          <Table.Th></Table.Th>
          <Table.Th></Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {plates.length === 0 && (
          <Table.Tr>
            <Table.Td colSpan={6} style={{ fontStyle: 'italic', color: 'var(--mantine-color-gray-5)' }}>
              {t('vehicleDetail.plates.none')}
            </Table.Td>
          </Table.Tr>
        )}
        {plates.map((p) => (
          <Table.Tr key={p.id}>
            <Table.Td style={{ fontFamily: 'monospace' }}>{p.plate}</Table.Td>
            <Table.Td>{p.canton}</Table.Td>
            <Table.Td>{formatDateOnly(p.validFrom, locale)}</Table.Td>
            <Table.Td>{until(p)}</Table.Td>
            <Table.Td>
              <Group gap="xs">
                {p.isInterchangeable && <Badge tone="purple">{t('vehicleDetail.plates.wechselschild')}</Badge>}
                {p.source === 'workshop_before_vin' && <Badge tone="informational">{t('vehicleDetail.plates.fromWorkshop')}</Badge>}
              </Group>
            </Table.Td>
            <Table.Td>
              {onEnd && !voided(p) && (p.validTo === null || p.validTo >= today) && (
                <Button variant="subtle" size="xs" onClick={() => onEnd(p)}>
                  {t('vehicleDetail.plates.end')}
                </Button>
              )}
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
    </Stack>
  )
}
