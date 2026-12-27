import type { TFunction } from 'i18next'
import type { ServicePackageRead } from '../api/types'
import { formatNumber } from './format'

/**
 * The labour time of a package of the Servicekatalog, as its column «Zeit» writes it: «0.5 h», «9 AW»,
 * «–» without labour, a sentence when its positions are typed in both units. The catalogue page (Verwaltung)
 * and the «Schnellwahl» of a workshop order write it the same way (KAN-1667); the unit words are texts
 * every screen has (`packageTime`, part `core`).
 *
 * KAN-1366: written as the order writes a time (`formatLabourTime`: «1 h», «0.75 h»), never «1.00 h».
 */
export function packageTimeText(t: TFunction, pkg: Pick<ServicePackageRead, 'positions'>): string {
  const times = pkg.positions.flatMap((position) => (position.time ? [position.time] : []))
  if (times.length === 0) return '–'
  if (new Set(times.map((time) => time.unit)).size > 1) return t('packageTime.mixed')
  const total = times.reduce((sum, time) => sum + Number(time.quantity), 0)
  return `${formatNumber(total)} ${t(`packageTime.${times[0].unit}`)}`
}
