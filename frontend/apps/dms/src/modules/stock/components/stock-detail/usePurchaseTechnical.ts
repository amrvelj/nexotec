import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { ConfigurationRead, EarlierOdometerRead, TakeOverTyres } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { parseMileage } from '../../../../shared/mileage'
import { formatKilometres } from '../../../../shared/format'

/** The booking's bound on the keys handed over (`RecordPurchaseRequest`); its km's is the shared
 * `MAX_MILEAGE_KM`, which `parseMileage` holds. */
export const MAX_KEYS = 20
export const TYRES: TakeOverTyres[] = ['summer_mounted', 'summer_and_winter', 'winter_mounted']

/** What the part adds to the booking (KAN-1265 PR 12b, ruling bb). */
export interface PurchaseTechnicalFacts {
  odometerKm: number
  keyCount: number
  tyres: TakeOverTyres
  takeOverCondition?: string
}

export type PurchaseTechnicalOpen = 'odometerKm' | 'odometerKmInvalid' | 'odometerKmTooHigh' | 'keyCount'

/**
 * KAN-1265 PR 12b (ADR-432; Anto, 25.12.2026, rulings bb, ee, ii, jj): the state of the purchase's
 * «Technische Angaben». The km starts empty, the km known before as its hint (ii: the booking's own
 * comparison, `GET …/earlier-odometer`, never a guess of the screen's); a lower one is said in amber
 * while it is typed and booked as typed (jj, cc: never refused, never asked). The keys start at 2, the
 * tyres at «Sommerreifen montiert» (bb). The Typenschein-Nr. is the configuration's (ee): prefilled
 * from it, and a typed or changed one is saved there by Vehicle's PATCH before the booking
 * (`saveTypeApproval`), never sent with it (rule 12).
 */
export function usePurchaseTechnical({
  stockItemId,
  configuration,
}: {
  stockItemId: string
  configuration: ConfigurationRead | null
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [km, setKm] = useState('')
  const [keyCountEntry, setKeyCount] = useState<NumberEntry>(2)
  const keyCount = figureOf(keyCountEntry)
  const [tyres, setTyres] = useState<TakeOverTyres>('summer_mounted')
  const [condition, setCondition] = useState('')
  // null while untouched: the field shows the configuration's own, and follows a save of it.
  const [typeApprovalTyped, setTypeApprovalTyped] = useState<string | null>(null)

  const earlierQuery = useQuery({
    queryKey: ['stock-item-earlier-odometer', stockItemId],
    queryFn: () => api.get<EarlierOdometerRead>(`/inventory/stock-items/${stockItemId}/earlier-odometer`),
    // Read afresh each time the purchase opens: a km edit or a storno since changes it.
    staleTime: 0,
  })
  const earlier = earlierQuery.data?.km != null ? earlierQuery.data : null

  const parsed = parseMileage(km)
  const odometerKm = parsed.kind === 'km' ? parsed.km : null
  const keys = keyCount !== '' && Number.isInteger(keyCount) && keyCount >= 0 && keyCount <= MAX_KEYS ? keyCount : null
  const below = odometerKm !== null && earlier?.km != null && odometerKm < earlier.km

  const configured = configuration?.typeApprovalNumber ?? ''
  const typeApproval = typeApprovalTyped ?? configured
  const typeApprovalChanged = configuration != null && typeApproval.trim() !== configured.trim()

  const problems = {
    odometerKm:
      parsed.kind === 'empty'
        ? t('stockDetail.purchase.technical.missing.odometerKm')
        : odometerKm === null
          ? t('stockDetail.purchase.technical.invalid.odometerKm')
          : undefined,
    keyCount: keys === null ? t('stockDetail.purchase.technical.missing.keyCount', { max: MAX_KEYS }) : undefined,
  }
  const open: PurchaseTechnicalOpen[] = [
    ...(problems.odometerKm === undefined
      ? []
      : [parsed.kind === 'empty' ? ('odometerKm' as const) : parsed.kind === 'tooHigh' ? ('odometerKmTooHigh' as const) : ('odometerKmInvalid' as const)]),
    ...(problems.keyCount === undefined ? [] : ['keyCount' as const]),
  ]

  return {
    km,
    setKm,
    keyCount: keyCountEntry,
    setKeyCount,
    tyres,
    setTyres,
    condition,
    setCondition,
    typeApproval,
    setTypeApproval: setTypeApprovalTyped,
    earlier,
    below,
    odometerKm,
    problems,
    open,
    /** The tile's line: the km once it is one, else what the part asks for (the board's). */
    detail: odometerKm !== null ? formatKilometres(odometerKm) : t('stockDetail.purchase.technical.tileOpen'),
    /** Something was typed or chosen against the defaults: leaving asks first (ADR-401). */
    typed: km.trim() !== '' || keyCount !== 2 || tyres !== 'summer_mounted' || condition.trim() !== '' || typeApprovalChanged,
    /** The facts the booking sends; call only once `open` is empty. */
    facts: (): PurchaseTechnicalFacts => ({
      odometerKm: odometerKm ?? 0,
      keyCount: keys ?? 0,
      tyres,
      ...(condition.trim() ? { takeOverCondition: condition.trim() } : {}),
    }),
    /** Ruling ee: a typed or changed Typenschein-Nr. is the configuration's — Vehicle's write, with its
     * If-Match, before the booking. Returns the configuration as saved, or null when there was nothing to
     * save. A refusal is thrown to the caller, which books nothing. */
    saveTypeApproval: async (): Promise<ConfigurationRead | null> => {
      if (configuration == null || !typeApprovalChanged) return null
      const saved = await api.patch<ConfigurationRead>(
        `/configurations/${configuration.id}`,
        { typeApprovalNumber: typeApproval.trim() || null },
        { 'If-Match': String(configuration.version) },
      )
      queryClient.setQueryData(['configuration', configuration.id], saved)
      setTypeApprovalTyped(null)
      return saved
    },
  }
}

export type PurchaseTechnical = ReturnType<typeof usePurchaseTechnical>
