import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Group, Loader, Stack, Text, UnstyledButton } from '@mantine/core'
import { FileText, Send } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, DocumentPreview, type BadgeTone } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { useCanWrite } from '../../../auth/useCanWrite'
import { closeOnly } from '../../../shared/closeOnly'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { formatDateTime } from '../../../shared/format'
import type { SalesDocumentDeliveryRead, SalesDocumentOwnerType, SalesDocumentRead } from '../../../api/types'
import { DocumentSendDialog } from './DocumentSendDialog'
import { isContractTextRefusal } from './contract-detail/useContractTerms'
import { useSalesDocuments } from './useSalesDocuments'

export interface SalesDocumentsSectionProps {
  ownerType: SalesDocumentOwnerType
  ownerId: string
  /** KAN-495 — an offer's live contract (`OfferRead.liveContractNumber`,
   * KAN-492): while it exists the offer prints no new document, so
   * «Dokument erzeugen» is disabled before the click and says why. */
  liveContractNumber?: string | null
  /** KAN-1034 — a cancelled offer is closed (KAN-921): it prints no new
   * document, so «Dokument erzeugen» is disabled and says why (ADR-061). */
  offerCancelled?: boolean
  /** KAN-1047 — a cancelled contract is closed too (Anto, 2026-12-15): no new
   * document, «Dokument erzeugen» disabled with its reason; the earlier
   * versions stay listed and can be opened. */
  contractCancelled?: boolean
  /** KAN-1329 — one of a pending contract's legal texts cannot print: the
   * server refuses the document as it refuses the signing, so «Dokument
   * erzeugen» is disabled with the same reason (ADR-061). */
  contractTextsBlocked?: boolean
  /** KAN-1328, KAN-955 — why a pending contract's own edits hold the print back: an
   * entry a field holds and will not save, a trade-in typed and not saved, or a save
   * still on its way. The paper the buyer signs says what the screen says (ADR-063),
   * as in the offer workspace (KAN-327). */
  editPendingReason?: string
}

/**
 * WP-8 PR-7 — the plain generate/list/preview shell: "Dokument erzeugen"
 * allocates the next version (append-only, never edited in place), the
 * version list is every prior generation, and selecting one re-renders it
 * deterministically from its own frozen `contentDefinition` (never a
 * cached PDF — there is no blob storage in this codebase). PR-8 extends
 * this same shell with the two-step build → review flow and the seller-
 * only margin panel beside the document (ADR-063, `DocumentPreview.
 * marginPanel`) — this component intentionally renders `marginPanel`-free
 * until then.
 */
/**
 * KAN-217 PR-8: the delivery chip follows the providers' reports — «Gesendet»
 * until one arrives, then «Zugestellt», on WhatsApp «Gelesen» (Anto,
 * 2026-12-11, Q1 option 2), or «Nicht zugestellt». KAN-1547: «Ausgang
 * unbekannt» when the provider did not answer the send — the message may have
 * gone, and nothing sends it again by itself (ADR-458).
 */
const DELIVERY_TONES: Record<string, BadgeTone> = {
  sent: 'informational',
  unknown: 'warning',
  delivered: 'success',
  read: 'success',
  undelivered: 'destructive',
  failed: 'destructive',
}

export function SalesDocumentsSection({
  ownerType,
  ownerId,
  liveContractNumber = null,
  offerCancelled = false,
  contractCancelled = false,
  contractTextsBlocked = false,
  editPendingReason,
}: SalesDocumentsSectionProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [pdfUrl, setPdfUrl] = useState<string | null>(null)
  const [pdfError, setPdfError] = useState<string | null>(null)
  const [generating, setGenerating] = useState(false)
  const [generateError, setGenerateError] = useState<string | null>(null)
  // KAN-266 — a generate retried after a lost response keeps its key, so the
  // server replays the version it built instead of building another. Every
  // generate that succeeds renews it: the next click is a new version.
  const generateKey = useIdempotencyKey()
  // KAN-1649 (ADR-104) — a document is generated with the deal's own right; reading, opening and
  // downloading one asks none.
  const canGenerate = useCanWrite(ownerType === 'offer' ? 'sales_offers' : 'sales_contracts')
  // KAN-217 PR-6 — the one send dialog, for the version shown. It asks the deal's right too, as the
  // server does (KAN-1841; Anto, 2026-12-28).
  const canUseSendDialog = useCanWrite('contact_send_dialog')
  const canSend = canUseSendDialog && canGenerate
  const [sending, setSending] = useState<object | null>(null) // one object for each opening of the dialog
  const [sendNotice, setSendNotice] = useState<{ tone: 'success' | 'unknown' | 'failed'; text: string } | null>(null)

  const blockedByContract = canGenerate && ownerType === 'offer' && liveContractNumber != null
  const blockedByCancellation = canGenerate && ownerType === 'offer' && offerCancelled && !blockedByContract
  const blockedByContractCancellation = canGenerate && ownerType === 'contract' && contractCancelled
  const blockedByTexts = canGenerate && ownerType === 'contract' && contractTextsBlocked && !blockedByContractCancellation
  const blockedByEdit = canGenerate && ownerType === 'contract' && editPendingReason !== undefined && !blockedByContractCancellation
  // The deal refuses a new document — an offer's live contract, a cancellation
  // of either, a contract text that cannot print, or an entry on a contract that
  // is not saved — and the section says which beneath the button (ADR-061). A reason of the
  // button's, so it goes with it.
  const documentRefused =
    blockedByContract || blockedByCancellation || blockedByContractCancellation || blockedByTexts || blockedByEdit

  const basePath = ownerType === 'offer' ? `/sales/offers/${ownerId}` : `/sales/contracts/${ownerId}`

  const documentsQuery = useSalesDocuments(ownerType, ownerId)

  const documents = documentsQuery.data?.items ?? []
  // KAN-955 — while the list is read again (the signing may have printed a newer version), or after
  // that read failed, the version shown may be outdated: «Senden» waits for the current list.
  const listIsCurrent = documentsQuery.isSuccess && documentsQuery.fetchStatus === 'idle'
  const newest = documents[0] ?? null

  // The newest version is shown until the user opens an older one. A newer one that arrives while
  // the newest is shown takes its place (KAN-955: the signing prints a contract that changed), so
  // «Senden» never sends the outdated one unasked; an older one the user opened stays open.
  const newestShown = useRef<string | null>(null)
  useEffect(() => {
    if (newest == null) return
    const before = newestShown.current
    newestShown.current = newest.id
    setSelectedId((shown) => (shown == null || shown === before ? newest.id : shown))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newest?.id])

  useEffect(() => {
    if (!selectedId) {
      setPdfUrl(null)
      return
    }
    let cancelled = false
    let objectUrl: string | null = null
    setPdfError(null)
    void api
      .getBlobUrl(`/sales/documents/${selectedId}/pdf`)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url)
          return
        }
        objectUrl = url
        setPdfUrl(url)
      })
      .catch(() => {
        if (!cancelled) setPdfError(t('salesDocuments.previewError'))
      })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [selectedId, t])

  // KAN-67 — a contract with no vehicle or no price is refused by reason
  // (409), never printed empty; the refusal is said here in the user's
  // language, never the backend's English message. KAN-495 — an offer whose
  // contract was made after this page loaded is refused the same way.
  const generateRefusalMessage = (err: unknown): string => {
    // KAN-1329 — a standard text that cannot print (409, or 422 for a placeholder without a value).
    if (isContractTextRefusal(err)) return apiRefusalText(t, err, 'salesDocuments.errors.generic')
    const details = err instanceof ApiError && err.status === 409 ? (err.details as { reason?: unknown; contractNumber?: unknown } | null) : null
    const reason = details?.reason
    if (reason === 'missing_vehicle') return t('salesDocuments.errors.missingVehicle')
    if (reason === 'missing_price') return t('salesDocuments.errors.missingPrice')
    if (reason === 'offer_has_contract') return t('salesDocuments.liveContract', { contractNumber: String(details?.contractNumber ?? '—') })
    if (reason === 'offer_cancelled') return t('salesDocuments.offerCancelled')
    if (reason === 'contract_cancelled') return t('salesDocuments.contractCancelled')
    // KAN-955 — a standard text nobody can fill (A-RULE-4) is named, with its placeholder.
    return apiRefusalText(t, err, 'salesDocuments.errors.generic')
  }

  const generate = async () => {
    setGenerating(true)
    setGenerateError(null)
    try {
      const path = `${basePath}/documents`
      const created = await api.post<SalesDocumentRead>(path, undefined, generateKey.headers([path]))
      generateKey.renew()
      await queryClient.invalidateQueries({ queryKey: ['sales-documents', ownerType, ownerId] })
      // FR-S-13 (KAN-928 PR-3): a generation writes a version too.
      void queryClient.invalidateQueries({ queryKey: ['sales-versions', ownerType, ownerId] })
      setSelectedId(created.id)
    } catch (err) {
      setGenerateError(generateRefusalMessage(err))
      // KAN-495: a contract made after this page loaded — reload the offer, so
      // the action is disabled with its reason instead of refused again.
      // KAN-1034: likewise an offer cancelled after this page loaded.
      const refusedReason = err instanceof ApiError ? err.details?.reason : undefined
      if (ownerType === 'offer' && (refusedReason === 'offer_has_contract' || refusedReason === 'offer_cancelled')) {
        void queryClient.invalidateQueries({ queryKey: ['sales-offer', ownerId] })
      }
      // KAN-1047: a contract cancelled after this page loaded.
      if (ownerType === 'contract' && refusedReason === 'contract_cancelled') {
        void queryClient.invalidateQueries({ queryKey: ['sales-contract', ownerId] })
      }
      // KAN-1329: a contract text the Betrieb changed after this page loaded.
      if (ownerType === 'contract' && isContractTextRefusal(err)) {
        void queryClient.invalidateQueries({ queryKey: ['sales-contract-terms', ownerId] })
      }
    } finally {
      setGenerating(false)
    }
  }

  const deliveryChip = (delivery: SalesDocumentDeliveryRead) => (
    <Badge tone={DELIVERY_TONES[delivery.status] ?? 'slate'} dot>
      {t('salesDocuments.send.chip', {
        status: t(`salesDocuments.send.status.${delivery.status}`),
        channel: t(`salesDocuments.send.channel.${delivery.channel}`),
        date: formatDateTime(delivery.sentAt),
      })}
    </Badge>
  )

  const selected = documents.find((d) => d.id === selectedId) ?? null

  return (
    <Stack gap="sm">
      <Group justify="space-between">
        <Text fw={600} size="sm">
          {t('salesDocuments.title')}
        </Text>
        <Group gap="xs">
          {canSend && selected != null && (
            <Button
              size="xs"
              variant="default"
              leftSection={<Send size={14} />}
              disabled={!listIsCurrent}
              onClick={() => setSending({})}
            >
              {t('salesDocuments.send.action')}
            </Button>
          )}
          {/* KAN-948 (ADR-061): the screen's one primary is the header's; a
              section's own action is never a second filled button. */}
          {canGenerate && (
            <Button
              size="xs"
              variant="default"
              leftSection={<FileText size={14} />}
              loading={generating}
              disabled={documentRefused}
              onClick={() => void generate()}
            >
              {t('salesDocuments.generate')}
            </Button>
          )}
        </Group>
      </Group>

      {sendNotice && (
        <Alert
          color={sendNotice.tone === 'success' ? 'green' : sendNotice.tone === 'unknown' ? 'yellow' : 'red'}
          py="xs"
          withCloseButton
          closeButtonLabel={t('common.dismiss')}
          onClose={() => setSendNotice(null)}
        >
          {sendNotice.text}
        </Alert>
      )}

      {selected != null && (
        <DocumentSendDialog
          documentId={selected.id}
          opened={sending !== null}
          onClose={() => setSending(null)}
          onSent={(delivery) => {
            setSending(closeOnly(sending))
            setSendNotice(
              delivery.status === 'sent'
                ? { tone: 'success', text: t('salesDocuments.send.success', { channel: t(`salesDocuments.send.channel.${delivery.channel}`) }) }
                : delivery.status === 'unknown'
                  ? { tone: 'unknown', text: t('salesDocuments.send.unknownResult') }
                  : { tone: 'failed', text: t('salesDocuments.send.failedResult') },
            )
            void queryClient.invalidateQueries({ queryKey: ['sales-documents', ownerType, ownerId] })
          }}
        />
      )}

      {/* An action, not a field: its reason is said (ADR-061; Anto, 2026-10-29). */}
      {blockedByContract && (
        <Text size="sm" c="dimmed">
          {t('salesDocuments.liveContract', { contractNumber: liveContractNumber })}
        </Text>
      )}
      {blockedByCancellation && (
        <Text size="sm" c="dimmed">
          {t('salesDocuments.offerCancelled')}
        </Text>
      )}
      {blockedByContractCancellation && (
        <Text size="sm" c="dimmed">
          {t('salesDocuments.contractCancelled')}
        </Text>
      )}
      {blockedByEdit && (
        <Text size="sm" c="dimmed">
          {editPendingReason}
        </Text>
      )}
      {blockedByTexts && (
        <Text size="sm" c="dimmed">
          {t('contractDetail.terms.confirmBlocked')}
        </Text>
      )}

      {generateError && (
        <Alert color="red" py="xs" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setGenerateError(null)}>
          {generateError}
        </Alert>
      )}

      {documentsQuery.isLoading && <Loader size="sm" />}

      {documentsQuery.isError && (
        <Alert color="red" py="xs">
          {t('salesDocuments.errors.listFailed')}
          <Button size="xs" variant="default" ml="sm" loading={documentsQuery.isFetching} onClick={() => void documentsQuery.refetch()}>
            {t('common.retry')}
          </Button>
        </Alert>
      )}

      {documentsQuery.isSuccess && documents.length === 0 && (
        <Text size="sm" c="dimmed">
          {t('salesDocuments.empty')}
        </Text>
      )}

      {documents.length > 0 && (
        <Group align="flex-start" gap="lg" wrap="nowrap">
          <Stack gap={4} style={{ flex: '0 0 200px' }}>
            {documents.map((doc) => (
              <UnstyledButton
                key={doc.id}
                onClick={() => setSelectedId(doc.id)}
                p="xs"
                style={{
                  borderRadius: 6,
                  backgroundColor: doc.id === selectedId ? 'var(--mantine-color-purple-1)' : undefined,
                }}
              >
                <Text size="sm" fw={doc.id === selectedId ? 600 : 400}>
                  {t('salesDocuments.documentNumber', { n: doc.version })}
                </Text>
                <Text size="xs" c="dimmed">
                  {formatDateTime(doc.renderedAt)} · {doc.correspondenceLanguage.toUpperCase()}
                </Text>
                {doc.lastDelivery && <div style={{ marginTop: 4 }}>{deliveryChip(doc.lastDelivery)}</div>}
              </UnstyledButton>
            ))}
          </Stack>

          <div style={{ flex: 1, minWidth: 0 }}>
            <DocumentPreview
              src={pdfUrl}
              title={selectedId ? t('salesDocuments.documentNumber', { n: documents.find((d) => d.id === selectedId)?.version ?? '' }) : ''}
              correspondenceLanguage={documents.find((d) => d.id === selectedId)?.correspondenceLanguage?.toUpperCase()}
              loading={pdfUrl == null && pdfError == null}
              error={pdfError}
              onDownload={() => {
                if (pdfUrl) window.open(pdfUrl, '_blank', 'noopener')
              }}
              downloadLabel={t('salesDocuments.download')}
              loadingLabel={t('common.loading')}
            />
          </div>
        </Group>
      )}
    </Stack>
  )
}
