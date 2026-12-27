// KAN-1263 (Anto, 22.12.2026, answers 2 and 5): what the take-in's search shows while the user
// types — our own data only, never auto-i-dat (each of its look-ups may be billed): the Betrieb's
// stock, the vehicle register, and for each car found whether the Betrieb already holds it.
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import { vehicleLabel } from '../../../vehicle'
import { normalisedVin } from '../../../../shared/vin'
import type { StockHoldingList, StockItemPage, VehicleSearchResult } from '../../../../api/types'

/** The search starts at two characters, after a pause in typing. */
export const INTAKE_SEARCH_MIN_LENGTH = 2
const PAUSE_MS = 300
const LIMIT = 5

/** A car the Betrieb holds — it is shown, never taken in a second time. */
export interface IntakeHeldCar {
  stockItemId: string
  stockNumber: string
  name: string
  createdAt: string
  /** The typed text is a whole VIN, Stammnummer or Kontrollschild of this very car (Anto,
   * 23.12.2026, answer 11): only then it is the warning. Found by name or part of an identifier it
   * is a plain line — the user may well be taking in another car of that name. */
  named: boolean
}

/** A car of the vehicle register the Betrieb does not hold: picking it identifies it by its VIN. */
export interface IntakeRegisterHit {
  id: string
  vin: string
  name: string
  plate: string | null
  stammnummer: string | null
  firstRegistrationDate: string | null
}

export interface IntakeSearch {
  /** The text searched for (trimmed, after the pause); empty below two characters. */
  term: string
  /** Every read for `term` has answered. */
  settled: boolean
  held: IntakeHeldCar[]
  hits: IntakeRegisterHit[]
  /** `term` is a whole identifier (VIN, Stammnummer, Kontrollschild) of a car the Betrieb holds:
   * that car is shown, and nothing is identified or started under this text. False where the reads
   * that would say so failed — the create's 409 `vin_already_in_stock` then still refuses. */
  namedCarIsHeld: boolean
}

export function useIntakeSearch(query: string): IntakeSearch {
  const [paused] = useDebouncedValue(query.trim(), PAUSE_MS)
  const term = paused.length >= INTAKE_SEARCH_MIN_LENGTH ? paused : ''
  const enabled = term !== ''
  const q = encodeURIComponent(term)

  const stock = useQuery({
    queryKey: ['stock-intake', 'stock', term],
    queryFn: () => api.get<StockItemPage>(`/inventory/stock-items?q=${q}&limit=${LIMIT}`),
    enabled,
  })
  const register = useQuery({
    queryKey: ['stock-intake', 'register', term],
    queryFn: () => api.get<VehicleSearchResult>(`/vehicle-mdm/search?q=${q}&limit=${LIMIT}`),
    enabled,
  })
  // A whole identifier names a car even where the register has none yet (a pipeline car's VIN is
  // on its configuration): the server tells a whole one from part of one.
  const heldByIdentifier = useQuery({
    queryKey: ['stock-intake', 'held', 'q', term],
    queryFn: () => api.get<StockHoldingList>(`/inventory/stock-items/held?q=${q}`),
    enabled,
  })

  const found = register.data
  const resolved = found?.resolved ?? null
  const registerCars = found
    ? resolved
      ? [{ ...resolved, plate: resolved.currentPlate }]
      : found.pickerCandidates.length > 0
        ? found.pickerCandidates.map((c) => ({ ...c, stammnummer: null, firstRegistrationDate: null }))
        : found.filtered.items.map((v) => ({ ...v, plate: v.plate ?? null }))
    : []
  const vehicleIds = registerCars.slice(0, LIMIT).map((c) => c.id)
  const heldByVehicle = useQuery({
    queryKey: ['stock-intake', 'held', 'vehicles', vehicleIds],
    queryFn: () =>
      api.get<StockHoldingList>(`/inventory/stock-items/held?${vehicleIds.map((id) => `vehicleId=${encodeURIComponent(id)}`).join('&')}`),
    enabled: enabled && vehicleIds.length > 0,
  })

  const settled =
    enabled &&
    !stock.isPending &&
    !register.isPending &&
    !heldByIdentifier.isPending &&
    (vehicleIds.length === 0 || !heldByVehicle.isPending)
  if (!settled) return { term, settled: false, held: [], hits: [], namedCarIsHeld: false }

  const held = new Map<string, Omit<IntakeHeldCar, 'named'> & { vin: string | null; vehicleId: string | null }>()
  for (const item of stock.data?.items ?? []) {
    if (item.leftStockAt != null) continue
    held.set(item.id, {
      stockItemId: item.id, stockNumber: item.stockNumber, name: item.vehicleLabel, createdAt: item.createdAt,
      vin: item.vin, vehicleId: item.vehicleId,
    })
  }
  for (const holding of [...(heldByIdentifier.data?.items ?? []), ...(heldByVehicle.data?.items ?? [])]) {
    if (held.has(holding.stockItemId)) continue
    held.set(holding.stockItemId, {
      stockItemId: holding.stockItemId, stockNumber: holding.stockNumber, name: holding.vehicleLabel, createdAt: holding.createdAt,
      vin: holding.vin, vehicleId: holding.vehicleId,
    })
  }
  const heldCars = [...held.values()]
  // The car a whole identifier names is the one held under it: by the server's own reading of the
  // text, as the register's car it resolves to, or as the VIN it spells.
  const underIdentifier = new Set((heldByIdentifier.data?.items ?? []).map((holding) => holding.stockItemId))
  const heldUnderIdentifier = underIdentifier.size > 0
  const wholeVin = normalisedVin(term)
  const isNamed = (h: (typeof heldCars)[number]) =>
    underIdentifier.has(h.stockItemId) ||
    (resolved !== null && h.vehicleId === resolved.id) ||
    (h.vin !== null && (h.vin === resolved?.vin || h.vin === wholeVin))
  const namedCarIsHeld = heldCars.some(isNamed)
  const hits = registerCars
    .slice(0, LIMIT)
    .filter((car) => !(heldUnderIdentifier && resolved?.id === car.id))
    .filter((car) => !heldCars.some((h) => h.vehicleId === car.id || (h.vin !== null && h.vin === car.vin)))
    .map((car) => ({
      id: car.id,
      vin: car.vin,
      name: vehicleLabel([car.make, car.model]) || car.vehicleNumber,
      plate: car.plate,
      stammnummer: car.stammnummer,
      firstRegistrationDate: car.firstRegistrationDate,
    }))
  return {
    term,
    settled: true,
    held: heldCars.map((car) => ({ stockItemId: car.stockItemId, stockNumber: car.stockNumber, name: car.name, createdAt: car.createdAt, named: isNamed(car) })),
    hits,
    namedCarIsHeld,
  }
}
