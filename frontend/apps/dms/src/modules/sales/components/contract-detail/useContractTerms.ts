import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { api, ApiError } from '../../../../api/client'
import type { SalesContractRead, SalesContractTermRead, SalesContractTermsRead } from '../../../../api/types'

/** The contract field that holds the seller's pick; the other two places are fixed texts. */
export const CHOICE_FIELD: Partial<Record<SalesContractTermRead['slot'], string>> = {
  warranty: 'warrantyTextCode',
  payment: 'paymentTextCode',
}

/** The texts of one contract, read again whenever the contract changes (its version is in the key:
 * a new buyer brings another language, a signing the frozen words). A contract cancelled before it
 * was signed has none, so none are asked for and the ones it showed while pending go. */
export function useContractTerms(contractId: string, contract: SalesContractRead | undefined): UseQueryResult<SalesContractTermsRead> {
  const hasTerms = contract !== undefined && (contract.status === 'pending' || contract.signedAt != null)
  return useQuery({
    queryKey: ['sales-contract-terms', contractId, contract?.version],
    queryFn: () => api.get<SalesContractTermsRead>(`/sales/contracts/${contractId}/terms`),
    enabled: hasTerms,
    // The same contract's texts stay while its next version loads, never another contract's.
    placeholderData: (previous, previousQuery) =>
      hasTerms && previousQuery?.queryKey[1] === contractId ? previous : undefined,
  })
}

const TEXT_REFUSALS: readonly unknown[] = [
  'contract_text_missing',
  'contract_text_unavailable',
  'standard_text_placeholder_unresolved',
]

/** Whether the server refused a print or a signing because of a text: `apiRefusalText` says which
 * reason, and what the page shows of the texts is out of date. */
export function isContractTextRefusal(err: unknown): boolean {
  return err instanceof ApiError && TEXT_REFUSALS.includes(err.details?.reason)
}

/** A fixed text (reservation of ownership, general terms) the Betrieb has none for: it is always on
 * the contract (Anto, 2026-12-22), so the server refuses the print and the signing. */
export function contractTermMissing(term: SalesContractTermRead): boolean {
  return term.code === null && !(term.slot in CHOICE_FIELD)
}

/** Whether one of a pending contract's texts refuses the print and the signing: a pick no longer in
 * the list, a placeholder without a value here, or a fixed text that is missing. */
export function contractTermsBlocked(terms: SalesContractTermsRead | undefined): boolean {
  return (terms?.terms ?? []).some(
    (term) => term.chosenUnavailable || (term.code !== null && term.text === null) || contractTermMissing(term),
  )
}
