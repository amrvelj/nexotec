import { Alert, Anchor, Button, Group, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ApiError, api } from '../../../api/client'
import type { PartsSupplierRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useReadsScreen } from '../../../auth/useReadsScreen'
import { retryUnlessRefused } from '../../../shared/refusal'
import { supplierHref } from '../partsOptions'
import { SupplierPartsCard } from './SupplierPartsCard'

/** A refusal or an unknown supplier is final: the section is simply not there (ADR-104). */
const isQuiet = (error: unknown) => error instanceof ApiError && (error.status === 403 || error.status === 404)

/**
 * The Parts section on a contact with the role «supplier» (KAN-963; section 3.2: «Parts adds its own
 * section to such a contact»). It shows what the Betrieb's parts store keeps about him, as T15's card,
 * and opens T15, where it is changed. The contact page decides whether he is a supplier at all (a
 * company contact holding the role, ruling 199); this section adds the rest: the user reads
 * «Teile» in this Betrieb (its licence Aftersales, ADR-258, and the reading right, KAN-872) — a
 * refusal or a 404 leaves no trace, so the technician sees no section (check 152). The contact's own role and
 * address stay the contact's.
 */
export function SupplierPartsSection({ contactId }: { contactId: string }) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const readsParts = useReadsScreen('/parts')
  const supplierQuery = useQuery({
    queryKey: ['parts-supplier', dealershipId, contactId],
    queryFn: () => api.get<PartsSupplierRead>(`/dealerships/${dealershipId}/parts/suppliers/${contactId}`),
    enabled: readsParts && dealershipId !== '' && contactId !== '',
    retry: (failureCount, error) => !isQuiet(error) && retryUnlessRefused(failureCount, error),
  })
  if (!readsParts || supplierQuery.isPending) return null
  if (supplierQuery.isError) {
    if (isQuiet(supplierQuery.error)) return null
    return (
      <Alert color="red" variant="light" title={t('parts.supplier.sectionLoadError')}>
        <Group justify="space-between" align="center">
          <Text fz="sm">{t('parts.supplier.sectionLoadErrorHint')}</Text>
          <Button size="xs" variant="default" onClick={() => void supplierQuery.refetch()}>
            {t('parts.article.reload')}
          </Button>
        </Group>
      </Alert>
    )
  }
  return (
    <SupplierPartsCard
      supplier={supplierQuery.data}
      footer={
        <Anchor component={Link} to={supplierHref(contactId)} fz="sm" mt="sm">
          {t('parts.supplier.openInParts')}
        </Anchor>
      }
    />
  )
}
