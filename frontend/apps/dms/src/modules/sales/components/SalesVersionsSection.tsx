import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button, Group, Loader, Modal, Stack, Table, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { api } from '../../../api/client'
import { formatCurrencyChf, formatDateOnly, formatDateTime, formatNumber } from '../../../shared/format'
import { useSalesDocuments } from './useSalesDocuments'
import type { SalesContractTermRead, SalesDocumentOwnerType, SalesVersionPage, SalesVersionRead } from '../../../api/types'

/** What the current offer or contract says now, for the side-by-side view (the same keys a version keeps). */
export interface SalesVersionCurrent {
  version: number
  vehicleLabel: string | null
  grossPrice: string | null
  listPrice?: string | null
  accessoriesTotal?: string | null
  discountAmount?: string | null
  tradeInValue?: string | null
  payable?: string | null
  tradeInLabel?: string | null
  basePrice?: string | null
  optionsTotal?: string | null
  discountType?: string | null
  discountValue?: string | null
  leasingDownPayment?: string | null
  leasingTermMonths?: number | null
  leasingKmPerYear?: number | null
  /** A contract's own, never an offer's (KAN-1376). */
  depositAmount?: string | null
  depositDueDate?: string | null
}

export interface SalesVersionsSectionProps {
  ownerType: SalesDocumentOwnerType
  ownerId: string
  current: SalesVersionCurrent
  /** KAN-1329 — a contract's legal texts as they read now; the version's own are its `terms`. */
  currentTerms?: SalesContractTermRead[]
}

type Row = { key: string; label: string; then: string; now: string }

// The kit's formatter takes the API's decimal string itself (ADR-076 as amended): never through a float.
const money = (value: unknown) =>
  value == null || value === '' ? '—' : formatCurrencyChf(typeof value === 'number' ? value : String(value))
const count = (value: unknown) => (value == null || value === '' ? '—' : formatNumber(Number(value)))
/** A discount as it was entered: a percentage, or an amount in CHF. */
const discount = (type: unknown, value: unknown) =>
  value == null || value === '' ? '—' : type === 'percent' ? `${formatNumber(Number(value))} %` : money(value)
const day = (value: unknown) => (value == null || value === '' ? '—' : formatDateOnly(String(value)))
const text = (value: unknown) => (value == null || value === '' ? '—' : String(value))

/** The vehicle as a version recorded it: the snapshot's label, else its make and model. */
function snapshotVehicle(snapshot: Record<string, unknown> | null | undefined): string {
  if (!snapshot) return '—'
  const label = snapshot.label ?? snapshot.vehicleLabel
  if (typeof label === 'string' && label !== '') return label
  const parts = [snapshot.make, snapshot.model, snapshot.trim].filter((part) => typeof part === 'string' && part !== '')
  return parts.length > 0 ? parts.join(' ') : '—'
}

/**
 * FR-S-13 (KAN-928 PR-3): the versions of an offer or a contract, newest first — one per
 * generated document and, for a contract, its final one at signing — with when, who and the
 * price incl. VAT (ADR-057: one gross price). «Vergleichen mit aktuell» opens a version
 * read-only beside the offer or contract as it is now; a figure that differs is marked.
 * Every version is the server's, never worked out here. A version says which document of the list
 * beside it it is — the two are numbered apart, since a signing takes a version of its own, after
 * the one of the document it may have written (KAN-955) — and the signed one that it has none of
 * its own (KAN-1330).
 */
export function SalesVersionsSection({ ownerType, ownerId, current, currentTerms }: SalesVersionsSectionProps) {
  const { t } = useTranslation()
  const [compared, setCompared] = useState<SalesVersionRead | null>(null)
  const basePath = ownerType === 'offer' ? `/sales/offers/${ownerId}` : `/sales/contracts/${ownerId}`
  // The entity's own version is in the key: a signing or another change reads the list again.
  const versions = useQuery({
    queryKey: ['sales-versions', ownerType, ownerId, current.version],
    queryFn: () => api.get<SalesVersionPage>(`${basePath}/versions`),
  })

  const documents = useSalesDocuments(ownerType, ownerId).data?.items ?? []
  /** What the version is: signed, and which document it printed (nothing until the list is read). */
  const natureOf = (version: SalesVersionRead): string[] => {
    const document = documents.find((d) => d.id === version.documentId)
    return [
      ...(version.kind === 'confirmed' ? [t('salesDocuments.versions.signed')] : []),
      ...(version.documentId == null ? [t('salesDocuments.versions.noDocument')] : []),
      ...(document ? [t('salesDocuments.documentNumber', { n: document.version })] : []),
    ]
  }

  const rows = (version: SalesVersionRead): Row[] => {
    const pricing = version.pricing as Record<string, unknown>
    const tradeIn = (version.tradeIn ?? null) as Record<string, unknown> | null
    // A version written before the contract held legal texts has none to compare.
    const terms = version.terms as Record<string, { text?: string }> | null | undefined
    const termRows: Row[] = terms
      ? (['warranty', 'payment', 'title_retention', 'general_terms'] as const).map((slot) => ({
          key: slot,
          label: t(`contractDetail.terms.slot.${slot}`),
          then: text(terms[slot]?.text),
          now: text(currentTerms?.find((term) => term.slot === slot)?.text),
        }))
      : []
    return [
      { key: 'vehicle', label: t('salesDocuments.versions.fields.vehicle'), then: snapshotVehicle(version.vehicleSnapshot as Record<string, unknown> | null), now: text(current.vehicleLabel) },
      { key: 'basePrice', label: t('salesDocuments.versions.fields.basePrice'), then: money(pricing.basePrice), now: money(current.basePrice) },
      { key: 'optionsTotal', label: t('salesDocuments.versions.fields.optionsTotal'), then: money(pricing.optionsTotal), now: money(current.optionsTotal) },
      { key: 'listPrice', label: t('salesDocuments.versions.fields.listPrice'), then: money(pricing.listPrice), now: money(current.listPrice) },
      { key: 'accessoriesTotal', label: t('salesDocuments.versions.fields.accessoriesTotal'), then: money(pricing.accessoriesTotal), now: money(current.accessoriesTotal) },
      { key: 'discount', label: t('salesDocuments.versions.fields.discount'), then: discount(pricing.discountType, pricing.discountValue), now: discount(current.discountType, current.discountValue) },
      { key: 'discountAmount', label: t('salesDocuments.versions.fields.discountAmount'), then: money(pricing.discountAmount), now: money(current.discountAmount) },
      { key: 'grossPrice', label: t('salesDocuments.versions.grossPrice'), then: money(pricing.grossPrice), now: money(current.grossPrice) },
      { key: 'tradeIn', label: t('salesDocuments.versions.fields.tradeIn'), then: text(tradeIn?.label), now: text(current.tradeInLabel) },
      { key: 'tradeInValue', label: t('salesDocuments.versions.fields.tradeInValue'), then: money(tradeIn?.value), now: money(current.tradeInValue) },
      { key: 'payable', label: t('salesDocuments.versions.fields.payable'), then: money(pricing.payable), now: money(current.payable) },
      { key: 'leasingDownPayment', label: t('salesDocuments.versions.fields.leasingDownPayment'), then: money(pricing.leasingDownPayment), now: money(current.leasingDownPayment) },
      { key: 'leasingTermMonths', label: t('salesDocuments.versions.fields.leasingTermMonths'), then: count(pricing.leasingTermMonths), now: count(current.leasingTermMonths) },
      { key: 'leasingKmPerYear', label: t('salesDocuments.versions.fields.leasingKmPerYear'), then: count(pricing.leasingKmPerYear), now: count(current.leasingKmPerYear) },
      ...(ownerType === 'contract'
        ? [
            { key: 'depositAmount', label: t('salesDocuments.versions.fields.depositAmount'), then: money(pricing.depositAmount), now: money(current.depositAmount) },
            { key: 'depositDueDate', label: t('salesDocuments.versions.fields.depositDueDate'), then: day(pricing.depositDueDate), now: day(current.depositDueDate) },
          ]
        : []),
      ...(currentTerms ? termRows : []),
    ]
  }

  const items = versions.data?.items ?? []

  return (
    <Stack gap="xs" mt="lg" data-testid="sales-versions">
      <Text fw={600}>{t('salesDocuments.versions.title')}</Text>
      {versions.isLoading && <Loader size="sm" />}
      {versions.isError && (
        <Text size="sm" c="red">
          {t('salesDocuments.versions.loadError')}
        </Text>
      )}
      {versions.isSuccess && items.length === 0 && (
        <Text size="sm" c="dimmed">
          {t('salesDocuments.versions.empty')}
        </Text>
      )}
      {items.length > 0 && (
        <Table>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t('salesDocuments.versions.version')}</Table.Th>
              <Table.Th>{t('salesDocuments.versions.createdAt')}</Table.Th>
              <Table.Th>{t('salesDocuments.versions.createdBy')}</Table.Th>
              <Table.Th style={{ textAlign: 'right' }}>{t('salesDocuments.versions.grossPrice')}</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {items.map((version) => (
              <Table.Tr key={version.id} data-testid={`sales-version-${version.versionNumber}`}>
                <Table.Td>
                  {t('salesDocuments.versions.versionNumber', { n: version.versionNumber })}
                  {natureOf(version).map((words) => (
                    <Text key={words} span size="xs" c="dimmed">
                      {' · '}
                      {words}
                    </Text>
                  ))}
                </Table.Td>
                <Table.Td>{formatDateTime(version.createdAt)}</Table.Td>
                <Table.Td>{version.createdByLabel ?? t('salesDocuments.versions.unknownUser')}</Table.Td>
                <Table.Td style={{ textAlign: 'right' }}>{money((version.pricing as Record<string, unknown>).grossPrice)}</Table.Td>
                <Table.Td>
                  <Button variant="subtle" size="xs" onClick={() => setCompared(version)}>
                    {t('salesDocuments.versions.compare')}
                  </Button>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Modal
        opened={compared !== null}
        onClose={() => setCompared(null)}
        title={compared ? t('salesDocuments.versions.compareTitle', { n: compared.versionNumber }) : ''}
        size="lg"
      >
        {compared && (
          <Table data-testid="sales-version-compare">
            <Table.Thead>
              <Table.Tr>
                <Table.Th />
                <Table.Th>{t('salesDocuments.versions.versionNumber', { n: compared.versionNumber })}</Table.Th>
                <Table.Th>{t('salesDocuments.versions.current')}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows(compared).map((row) => {
                const differs = row.then !== row.now
                return (
                  <Table.Tr key={row.key} data-testid={`compare-${row.key}`} data-differs={differs ? 'true' : 'false'}>
                    <Table.Td>{row.label}</Table.Td>
                    <Table.Td>{row.then}</Table.Td>
                    <Table.Td fw={differs ? 700 : undefined}>
                      <Group gap={4}>
                        {row.now}
                        {differs && (
                          <Text span size="xs" c="dimmed">
                            ({t('salesDocuments.versions.changed')})
                          </Text>
                        )}
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                )
              })}
            </Table.Tbody>
          </Table>
          )}
        {compared?.documentId != null && (
          <Text size="xs" c="dimmed" mt="sm">
            {t('salesDocuments.versions.linesNote')}
          </Text>
        )}
      </Modal>
    </Stack>
  )
}
