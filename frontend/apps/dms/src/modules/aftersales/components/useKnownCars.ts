import { useCallback, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../../api/client'
import type { KnownCarRead } from '../../../api/types'
import { knownCar, newCarFields, type PlateFields } from './order-detail/usePlateAnswer'

/** A plate as the register compares it: canton and number, however it is spaced. */
export function plateKey(plate: string): string {
  return plate.toUpperCase().replace(/[^0-9A-Z]/g, '')
}

/** Canton and one to six digits: what the group's register knows as a Kontrollschild. */
export function isSwissPlate(text: string): boolean {
  return /^[A-Z]{2}[1-9]\d{0,5}$/.test(plateKey(text))
}

/** The assignments an answer is about: another car or another version is another question. */
function signature(cars: KnownCarRead[]): string {
  return cars.map((car) => `${car.plateId}:${car.version}`).join(' ')
}

/**
 * KAN-942 (Anto, 2026-12-24): the cars of the group that carry the plate the desk typed, and what it
 * says about them — this car, a new one, or a Wechselschild — before the order is saved. The answer
 * holds for exactly the cars it was given about. `configurationId`: a car before its VIN that is here
 * already; its Wechselschild, answered once, is not asked again.
 *
 * An answered plate that became free meanwhile stays answered: the new car carries it all the same, so
 * the question stays on screen as answered and a car with its record still takes the plate.
 */
export function useKnownCars({ enabled, plate, configurationId }: { enabled: boolean; plate: string; configurationId?: string }) {
  const queryClient = useQueryClient()
  const [given, setGiven] = useState<{ about: KnownCarRead[]; value: string } | null>(null)
  const query = (typed: string) => ({
    queryKey: ['service-order-create', 'known-cars', plateKey(typed), configurationId],
    queryFn: () =>
      api.get<KnownCarRead[]>(
        `/service-orders/known-cars?${new URLSearchParams({
          plate: plateKey(typed),
          ...(configurationId ? { vehicleConfigurationId: configurationId } : {}),
        }).toString()}`,
      ),
  })
  const search = useQuery({ ...query(plate), enabled: enabled && isSwissPlate(plate) })
  /** The cars the question is about: those that carry the plate now, else those an answer was given about. */
  const askedAbout = (typed: string, carrying: KnownCarRead[]) =>
    carrying.length === 0 && given !== null && plateKey(given.about[0]?.plate ?? '') === plateKey(typed) ? given.about : carrying
  const cars = enabled && isSwissPlate(plate) ? askedAbout(plate, search.data ?? []) : []
  const answerAbout = (about: KnownCarRead[]) =>
    given !== null && signature(given.about) === signature(about) ? given.value : null
  const answer = cars.length > 0 ? answerAbout(cars) : null
  const known = cars.find((car) => knownCar(car) === answer) ?? null
  const reset = useCallback(() => setGiven(null), [])

  return {
    cars,
    answer,
    open: cars.length > 0 && answer === null,
    /** «Ja, dieses Fahrzeug»: the car the order takes. */
    known,
    /** «Nein, neues Fahrzeug» or «Wechselschild». */
    newCar: newCarFields(answer, cars) !== null,
    choose: (value: string) => setGiven({ about: cars, value }),
    /** Another search, another order: nothing is answered yet. */
    reset,
    /** Asked now, never from the cache: what goes with the order, or null while a question is open.
     * `beforeVin`: the order's car has no record yet; a free plate enters the register with its VIN. */
    confirm: async (typed: string, beforeVin: boolean): Promise<PlateFields | null> => {
      if (!isSwissPlate(typed)) return {}
      const now = await queryClient.fetchQuery({ ...query(typed), staleTime: 0 })
      const about = askedAbout(typed, now)
      if (now.length === 0) return beforeVin ? {} : (newCarFields(answerAbout(about), about) ?? {})
      const value = answerAbout(now)
      if (value === null) return null
      // «This car» holds only while the form shows it as the order's car.
      return newCarFields(value, now) ?? (known !== null ? {} : null)
    },
    refetch: () => void search.refetch(),
  }
}
