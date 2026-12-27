// KAN-1265 PR 14b (Anto, 27.12.2026, ruling ww): «Fahrzeugdaten»'s «Motor», «Getriebe / Antrieb» and
// «Karosserie», as the board composes them («2.0 l · 147 kW (200 PS) · Diesel», «7-Gang DSG · Allrad»,
// «SUV · 5 Türen · 7 Sitze»). There is no engine name to read (the board's «TDI»): the line is made of
// what the car's configuration and the stock read carry, each part left out while it is not known, and
// the row is «—» when none is. The labels are the reference lists' (ADR-044), never a raw code.
import { useMemo } from 'react'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { formatNumber } from '../../../../shared/format'
import { useReferenceLabelLookup } from '../../../vehicle'
import type { ConfigurationRead, StockItemRead } from '../../../../api/types'

const NO_LISTS: readonly string[] = []

export interface EngineParts {
  displacementCcm?: number | null
  kw?: number | null
  ps?: number | null
  batteryKwh?: string | null
  fuel?: string | null
}

const joined = (parts: Array<string | null | undefined>): string | null => {
  const shown = parts.filter((part): part is string => part != null && part.trim() !== '')
  return shown.length > 0 ? shown.join(' · ') : null
}

/** «2.0 l · 147 kW (200 PS) · Diesel»; an electric car «210 kW (286 PS) · Batterie 77 kWh · Elektro». */
export function engineLine(t: TFunction, parts: EngineParts): string | null {
  const { displacementCcm, kw, ps, batteryKwh, fuel } = parts
  const power =
    kw != null && ps != null
      ? t('stockDetail.overview.spec.power', { kw, ps })
      : kw != null
        ? t('stockDetail.overview.spec.powerKw', { kw })
        : ps != null
          ? t('stockDetail.overview.spec.powerPs', { ps })
          : null
  return joined([
    displacementCcm != null && displacementCcm > 0 ? t('stockDetail.overview.spec.litres', { litres: formatNumber(displacementCcm / 1000, 1) }) : null,
    power,
    batteryKwh != null && Number(batteryKwh) > 0 ? t('stockDetail.overview.spec.battery', { kwh: formatNumber(Number(batteryKwh)) }) : null,
    fuel,
  ])
}

/** «7-Gang DSG · Allrad»: the gears and the gearbox in one part, then the drive. */
export function gearboxDriveLine(
  t: TFunction,
  parts: { gears?: number | null; transmission?: string | null; drivetrain?: string | null },
): string | null {
  const gearbox = [parts.gears != null && parts.gears > 0 ? t('stockDetail.overview.spec.gears', { count: parts.gears }) : null, parts.transmission]
    .filter((part): part is string => part != null && part.trim() !== '')
    .join(' ')
  return joined([gearbox, parts.drivetrain])
}

/** «SUV · 5 Türen · 7 Sitze». */
export function bodyLine(t: TFunction, parts: { body?: string | null; doors?: number | null; seats?: number | null }): string | null {
  return joined([
    parts.body,
    parts.doors != null && parts.doors > 0 ? t('stockDetail.overview.spec.doors', { count: parts.doors }) : null,
    parts.seats != null && parts.seats > 0 ? t('stockDetail.overview.spec.seats', { count: parts.seats }) : null,
  ])
}

export interface CarSpecFacts {
  engine: string | null
  gearboxDrive: string | null
  body: string | null
}

/**
 * The three lines for a car: the fuel, the gearbox and the body as the stock read names them (the
 * configuration's, else the vehicle record's — KAN-1321, KAN-1310; a body on a car without a configuration
 * is its own text, shown as written), the figures from the configuration's spec; the power the whole car's
 * (the read's `powerPs`, the system power where there is one). Only the lists a code names are read, under
 * the keys every label on the page uses (one cache, one batched request, KAN-940), and none unless `enabled`.
 */
export function useCarSpecFacts(
  item: Pick<StockItemRead, 'fuelType' | 'transmission' | 'bodyStyle' | 'powerPs' | 'configurationId'>,
  configuration: ConfigurationRead | null | undefined,
  enabled = true,
): CarSpecFacts {
  const { t } = useTranslation()
  const drivetrainCode = configuration?.drivetrain ?? null
  const bodyIsCode = item.configurationId != null
  const lists = useMemo(
    () =>
      enabled
        ? [
            ...(item.fuelType ? ['fuel_type'] : []),
            ...(item.transmission ? ['transmission'] : []),
            ...(item.bodyStyle && bodyIsCode ? ['body_style'] : []),
            ...(drivetrainCode ? ['drivetrain'] : []),
          ]
        : NO_LISTS,
    [enabled, item.fuelType, item.transmission, item.bodyStyle, bodyIsCode, drivetrainCode],
  )
  const labels = useReferenceLabelLookup(lists)
  const spec = configuration?.spec
  const label = (list: string, code: string | null | undefined) => (code ? labels.label(list, code) : null)
  return {
    engine: engineLine(t, {
      displacementCcm: spec?.displacementCcm,
      kw: spec?.systemKw ?? spec?.totalKw ?? spec?.kw,
      ps: item.powerPs ?? spec?.totalPs ?? spec?.ps,
      batteryKwh: spec?.batteryCapacityKwh,
      fuel: label('fuel_type', item.fuelType),
    }),
    gearboxDrive: gearboxDriveLine(t, {
      gears: spec?.gears,
      transmission: label('transmission', item.transmission),
      drivetrain: label('drivetrain', drivetrainCode),
    }),
    body: bodyLine(t, {
      body: bodyIsCode ? label('body_style', item.bodyStyle) : (item.bodyStyle ?? null),
      doors: spec?.doors,
      seats: spec?.seats,
    }),
  }
}
