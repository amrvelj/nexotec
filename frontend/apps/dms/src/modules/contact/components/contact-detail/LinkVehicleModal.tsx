import { useEffect, useState } from 'react'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { Button, Group, Modal, Select, Stack, Text, TextInput } from '@mantine/core'
import { submitShortcut } from '@nexotec/ui-kit'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import { translatedVehiclePartyRoleLabel } from '../../contactOptions'
import { vehiclePartyRefusalMessage } from '../../../../shared/partyAllocationRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'
import type { VehicleMdmRead, VehiclePartyRole, VehicleSearchResult } from '../../../../api/types'

export interface LinkVehicleModalProps {
  opened: boolean
  onClose: () => void
  onLinked: () => void
  contactId: string
}

/**
 * KAN-14 / FR-22 / FR-10 — the "link vehicle" overflow action the
 * Contact detail screen's `DetailHeader` was missing entirely.
 * `POST /contacts/{id}/vehicles` already existed (full CRUD, WP-3) with
 * no frontend caller anywhere — this is the first one. Vehicle search
 * reuses the exact one-search-box endpoint `VehiclesListPage.tsx` itself
 * calls (`GET /vehicle-mdm/search`), never a second lookup mechanism.
 */

/** What picking a vehicle needs — a resolved hit, a picker candidate and a
 * filtered row all carry it. */
type LinkCandidate = Pick<VehicleMdmRead, 'id' | 'vehicleNumber' | 'vin'> & { plate?: string | null }

/** KAN-82 — a full VIN, vehicle number, Stammnummer or plate comes back as
 * `resolved` (or, for a shared plate, `pickerCandidates`) with an empty
 * `filtered` page, so the candidates are read in that order. A shared
 * plate lists every car it names; nothing is preselected. */
function linkCandidates(result: VehicleSearchResult | undefined, withheldLabel: string): LinkCandidate[] {
  if (!result) return []
  // KAN-231: past the plate-read limit the hit resolves with its plate withheld.
  if (result.resolved) {
    const { currentPlate, currentPlateWithheld } = result.resolved
    return [{ ...result.resolved, plate: currentPlateWithheld ? withheldLabel : currentPlate }]
  }
  if (result.pickerCandidates.length > 0) return result.pickerCandidates
  return result.filtered.items
}
export function LinkVehicleModal({ opened, onClose, onLinked, contactId }: LinkVehicleModalProps) {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const [selectedVehicle, setSelectedVehicle] = useState<LinkCandidate | null>(null)
  const [role, setRole] = useState<VehiclePartyRole>('owner')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // KAN-266: one key per link submission; a retry after a failure reuses it,
  // another vehicle or role gets a new one, and so does every opening.
  const idempotency = useIdempotencyKey()
  // KAN-847: the submit is never held back; without a picked vehicle it says so and sends nothing.
  const missing = useMissingFields({
    vehicle: selectedVehicle ? undefined : t('contactDetail.linkVehicle.missing.vehicle'),
  })
  const resetMissing = missing.reset
  useEffect(() => {
    if (!opened) return
    idempotency.renew()
    resetMissing()
  }, [opened, idempotency, resetMissing])

  const searchQuery = useQuery({
    queryKey: ['vehicle-search-for-link', debouncedQuery],
    queryFn: () => api.get<VehicleSearchResult>(`/vehicle-mdm/search?q=${encodeURIComponent(debouncedQuery)}`),
    enabled: opened && debouncedQuery.length > 0,
  })
  const candidates = linkCandidates(searchQuery.data, t('vehicleDetail.plates.withheld'))

  const reset = () => {
    setQuery('')
    setSelectedVehicle(null)
    setRole('owner')
    setError(null)
  }

  const submit = async () => {
    if (!missing.guard() || !selectedVehicle) return
    setSubmitting(true)
    setError(null)
    try {
      const path = `/contacts/${contactId}/vehicles`
      const body = { vehicleId: selectedVehicle.id, role }
      await api.post(path, body, idempotency.headers([path, body]))
      idempotency.renew()
      reset()
      onLinked()
      onClose()
    } catch (err) {
      setError(vehiclePartyRefusalMessage(t, err, 'contactDetail.linkVehicle.error'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal
      opened={opened}
      onClose={() => {
        reset()
        onClose()
      }}
      title={t('contactDetail.linkVehicle.title')}
    >
      <Stack gap="sm" onKeyDown={submitShortcut(submit, submitting)}>
        {error && <Text size="sm" c="red">{error}</Text>}
        {selectedVehicle ? (
          <Group justify="space-between">
            <div>
              <Text size="sm" fw={600}>{selectedVehicle.vehicleNumber}</Text>
              <Text size="xs" c="dimmed" ff="monospace">{selectedVehicle.vin}</Text>
            </div>
            <Button variant="subtle" size="xs" onClick={() => setSelectedVehicle(null)}>
              {t('common.remove')}
            </Button>
          </Group>
        ) : (
          <>
            <TextInput
              label={t('contactDetail.linkVehicle.search')}
              value={query}
              onChange={(e) => setQuery(e.currentTarget.value)}
              placeholder={t('contactDetail.linkVehicle.searchPlaceholder')}
              error={missing.error('vehicle')}
              data-autofocus
            />
            {candidates.length > 0 && (
              <Stack gap={2}>
                {candidates.map((v) => (
                  <Button key={v.id} variant="default" size="xs" onClick={() => setSelectedVehicle(v)} justify="space-between" fullWidth>
                    {v.vehicleNumber} — {v.vin}
                    {v.plate ? ` — ${v.plate}` : ''}
                  </Button>
                ))}
              </Stack>
            )}
          </>
        )}

        <Select
          label={t('contactDetail.linkVehicle.role')}
          data={(['owner', 'keeper', 'driver'] as VehiclePartyRole[]).map((r) => ({
            value: r,
            label: translatedVehiclePartyRoleLabel(t, r),
          }))}
          value={role}
          onChange={(v) => setRole((v as VehiclePartyRole) ?? 'owner')}
        />

        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>{t('common.cancel')}</Button>
          <Button onClick={() => void submit()} loading={submitting}>
            {t('contactDetail.linkVehicle.confirm')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
