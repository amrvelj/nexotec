import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { ConfigurationRead, EarlierOdometerRead, PurchaseDraftRead, PurchaseDraftWrite, TakeOverTyres } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { parseMileage } from '../../../../shared/mileage'
import { formatKilometres, formatNumber } from '../../../../shared/format'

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
  draft = null,
}: {
  stockItemId: string
  configuration: ConfigurationRead | null
  /** KAN-1265 PR 13b: the draft resumed — its fields start the part instead of the defaults. */
  draft?: PurchaseDraftRead | null
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  // What the part starts with: the draft's, else the board's defaults (bb). Leaving asks only once
  // something differs from it (ADR-401).
  const [initial] = useState(() => ({
    // Shown as the field shows a typed km («61'000»), which `parseMileage` reads back.
    km: draft?.odometerKm != null ? formatNumber(draft.odometerKm) : '',
    keyCount: draft == null ? 2 : (draft.keyCount ?? ('' as const)),
    tyres: draft?.tyres ?? ('summer_mounted' as TakeOverTyres),
    condition: draft?.takeOverCondition ?? '',
  }))
  const [km, setKm] = useState(initial.km)
  const [keyCountEntry, setKeyCount] = useState<NumberEntry>(initial.keyCount)
  const keyCount = figureOf(keyCountEntry)
  const [tyres, setTyres] = useState<TakeOverTyres>(initial.tyres)
  const [condition, setCondition] = useState(initial.condition)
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
    /** Something was typed or chosen against what the part started with (the defaults or the draft):
     * leaving asks first (ADR-401). */
    typed:
      km.trim() !== initial.km ||
      keyCount !== initial.keyCount ||
      tyres !== initial.tyres ||
      condition.trim() !== initial.condition.trim() ||
      typeApprovalChanged,
    /** «Später weitermachen» (PR 13b): the part as it stands — a km not yet one, or keys out of bounds, are
     * left empty (the server would refuse them); the Typenschein-Nr. is the configuration's (`saveTypeApproval`). */
    draft: (): Pick<PurchaseDraftWrite, 'odometerKm' | 'keyCount' | 'tyres' | 'takeOverCondition'> => ({
      odometerKm,
      keyCount: keys,
      tyres,
      takeOverCondition: condition.trim() || null,
    }),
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
