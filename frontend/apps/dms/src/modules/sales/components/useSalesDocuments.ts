import { useQuery } from '@tanstack/react-query'
import { api } from '../../../api/client'
import type { SalesDocumentOwnerType, SalesDocumentPage } from '../../../api/types'

/** The documents of an offer or a contract, newest first: one read, shared by the document list
 * and the versions beside it, which name the document each version is. */
export function useSalesDocuments(ownerType: SalesDocumentOwnerType, ownerId: string) {
  return useQuery({
    queryKey: ['sales-documents', ownerType, ownerId],
    queryFn: () => api.get<SalesDocumentPage>(`/sales/${ownerType === 'offer' ? 'offers' : 'contracts'}/${ownerId}/documents`),
  })
}
