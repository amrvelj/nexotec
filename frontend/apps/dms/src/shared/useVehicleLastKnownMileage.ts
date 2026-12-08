import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import type { VehicleOdometerReadingRead } from '../api/types'
import { lastKnownReading } from './mileage'

/**
 * KAN-950 — the car's last known reading, wherever a mileage is typed for a car that has a
 * vehicle record: the record's readings (`GET /vehicle-mdm/{id}/odometer-readings`, FR-V-07's
 * current mileage), merged with what the screen itself knew (`own`, e.g. the stock item's
 * odometer or the replaced valuation's mileage) — the higher of the two, so a value below
 * either asks for confirmation. Shares the Vehicle 360's cache key; a refused or failed read
 * leaves only `own` (the field never blocks on it).
 */
export function useVehicleLastKnownMileage(vehicleId: string | null | undefined, own: number | null | undefined): number | null {
  const readings = useQuery({
    queryKey: ['vehicle-mdm', vehicleId, 'odometer-readings'],
    queryFn: () => api.get<VehicleOdometerReadingRead[]>(`/vehicle-mdm/${vehicleId}/odometer-readings`),
    enabled: Boolean(vehicleId),
    retry: false,
  })
  const recorded = readings.data ? lastKnownReading(readings.data) : null
  const candidates = [recorded, own ?? null].filter((v): v is number => v != null)
  return candidates.length > 0 ? Math.max(...candidates) : null
}
