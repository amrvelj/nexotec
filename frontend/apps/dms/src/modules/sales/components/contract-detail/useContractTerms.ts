import { keepPreviousData, useQuery, type UseQueryResult } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { SalesContractRead, SalesContractTermsRead } from '../../../../api/types'

/** The texts of one contract, read again whenever the contract changes (its version is in the key:
 * a new buyer brings another language, a signing the frozen words). A contract cancelled before it
 * was signed has none, so none are asked for. */
export function useContractTerms(contractId: string, contract: SalesContractRead | undefined): UseQueryResult<SalesContractTermsRead> {
  return useQuery({
    queryKey: ['sales-contract-terms', contractId, contract?.version],
    queryFn: () => api.get<SalesContractTermsRead>(`/sales/contracts/${contractId}/terms`),
    enabled: contract !== undefined && (contract.status === 'pending' || contract.signedAt != null),
    placeholderData: keepPreviousData,
  })
}

/** A text that would refuse the print and the signing: no longer in the list, or with a
 * placeholder that has no value here. */
export function contractTermsBlocked(terms: SalesContractTermsRead | undefined): boolean {
  return (terms?.terms ?? []).some((term) => term.chosenUnavailable || (term.code !== null && term.text === null))
}
