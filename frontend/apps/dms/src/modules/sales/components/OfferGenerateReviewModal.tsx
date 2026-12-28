import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Group, Loader, Modal, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { DocumentPreview, useHoldWhileSending } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { formatCurrencyChf } from '../../../shared/format'
import type { SalesDocumentRead, SalesOfferRead } from '../../../api/types'
import { apiRefusalText, isStaleVersion } from '../../../shared/apiRefusal'
import { NegativeMarginNotice } from './NegativeMarginNotice'

export interface OfferGenerateReviewModalProps {
  opened: boolean
  onClose: () => void
  offer: SalesOfferRead
  /** Called once the seller confirms — the caller re-fetches the offer
   * (now `status: 'open'`) and closes this modal from its own success
   * path, since a fresh If-Match is needed for the next mutation anyway. */
  onFinalized: (offer: SalesOfferRead) => void
  /** KAN-1564 (FR-S-23): «Bestätigen und kopieren» confirmed the offer and copied it into a new
   * draft for the next variant; the caller opens the copy. Without it the button is not offered. */
  onCopied?: (copy: SalesOfferRead) => void
}

/** Fills the dialog (its own ceiling is 90% of the screen) less the title, the toolbar and the
 * buttons, so the document is read without scrolling the dialog. */
const PREVIEW_HEIGHT = 'max(480px, calc(90dvh - 240px))'

/**
 * WP-8 PR-8 (ADR-063) — "generating an offer is two steps: build, then
 * review the rendered document in the contact's correspondence language
 * with the seller-only margin panel BESIDE it, never on it." Opening the
 * dialog runs step 1, the plain document-generation endpoint built in PR-7
 * (POST .../documents — no status change), without a click of its own
 * (KAN-1331: «Offerte generieren» was that click); step 2 shows the result via
 * the existing DocumentPreview component's own `marginPanel` prop and
 * only THEN offers the explicit "Bestätigen" action that transitions the
 * offer out of draft (POST .../finalize).
 */
export function OfferGenerateReviewModal({ opened, onClose, offer, onFinalized, onCopied }: OfferGenerateReviewModalProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [buildError, setBuildError] = useState<string | null>(null)
  const [document, setDocument] = useState<SalesDocumentRead | null>(null)
  const [pdfUrl, setPdfUrl] = useState<string | null>(null)
  // KAN-1331 — the document was built, its PDF could not be read. `previewRead` counts the
  // readings: «Erneut versuchen» reads again and never builds (each build is another version).
  const [previewFailed, setPreviewFailed] = useState(false)
  const [previewRead, setPreviewRead] = useState(0)
  const [finalizePending, setFinalizePending] = useState(false)
  const [finalizeError, setFinalizeError] = useState<string | null>(null)
  // KAN-266 — a build or confirm retried after a lost response keeps its
  // key: the server replays the document it built (no second version) or
  // the finalize it ran (no version conflict). Each success, and every
  // closing, renews the key.
  const documentKey = useIdempotencyKey()
  const finalizeKey = useIdempotencyKey()
  // KAN-1564: the copy that follows the confirmation has its own key, so a retried copy replays.
  const copyKey = useIdempotencyKey()
  // The offer the confirmation saved, while its copy has not been made (a refused copy): it stays
  // saved, the dialog says so and offers the copy again, or to go to the saved offer.
  const [savedUncopied, setSavedUncopied] = useState<SalesOfferRead | null>(null)
  const [copyPending, setCopyPending] = useState(false)
  const saved = useRef<SalesOfferRead | null>(null)
  // Which opening a build belongs to: an answer landing after the dialog was closed is dropped.
  const opening = useRef(0)
  const built = useRef(false)
  // ADR-063: what is confirmed is what was reviewed — the version the document was asked for, not
  // the one the page has read since. Building raises no version, so a colleague's change during or
  // after it is refused by the If-Match, never sent out in a price nobody saw on the document.
  const reviewed = useRef(offer.version)
  // Holds the focus while the dialog has nothing to press (KAN-946): marked for the opening, and
  // taken again by a button that goes with what it started. No ring: there is nothing to press on it.
  const content = useRef<HTMLDivElement>(null)
  const keepFocus = () => content.current?.focus()

  const build = async () => {
    const mine = opening.current
    reviewed.current = offer.version
    setDocument(null)
    setPdfUrl(null)
    setBuildError(null)
    setFinalizeError(null)
    try {
      const path = `/sales/offers/${offer.id}/documents`
      const created = await api.post<SalesDocumentRead>(path, undefined, documentKey.headers([path]))
      if (mine !== opening.current) return
      documentKey.renew()
      setDocument(created)
    } catch (err) {
      if (mine === opening.current) setBuildError(apiRefusalText(t, err, 'offerWorkspace.generate.buildError'))
    }
  }
  const rebuild = () => {
    keepFocus()
    void build()
  }
  const buildRef = useRef(build)
  buildRef.current = build

  useEffect(() => {
    if (!opened) {
      opening.current += 1
      built.current = false
      documentKey.renew()
      finalizeKey.renew()
      copyKey.renew()
      setSavedUncopied(null)
      saved.current = null
      setDocument(null)
      setPdfUrl(null)
      setBuildError(null)
      setFinalizeError(null)
    } else if (!built.current) {
      // Once per opening, also where StrictMode runs the effect twice.
      built.current = true
      void buildRef.current()
    }
  }, [opened, documentKey, finalizeKey, copyKey])

  useEffect(() => {
    setPreviewFailed(false)
    if (!document) return
    let cancelled = false
    let objectUrl: string | null = null
    void api
      .getBlobUrl(`/sales/documents/${document.id}/pdf`)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url)
          return
        }
        objectUrl = url
        setPdfUrl(url)
      })
      .catch(() => {
        if (!cancelled) setPreviewFailed(true)
      })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [document, previewRead])

  // KAN-1564: the saved offer copied into a new draft. A refusal leaves the saved offer as it is
  // (the server discards the configuration it copied) and is said here.
  const copySaved = async (saved: SalesOfferRead) => {
    keepFocus()
    setCopyPending(true)
    setFinalizeError(null)
    try {
      const path = `/sales/offers/${saved.id}/copy`
      const copy = await api.post<SalesOfferRead>(path, undefined, copyKey.headers([path]))
      copyKey.renew()
      setSavedUncopied(null)
      // The dialog leaves now: the saved offer may stand in the page's cache.
      queryClient.setQueryData(['sales-offer', saved.id], saved)
      onCopied?.(copy)
    } catch (err) {
      setSavedUncopied(saved)
      setFinalizeError(apiRefusalText(t, err, 'offerWorkspace.generate.copyError'))
    } finally {
      setCopyPending(false)
    }
  }

  const confirm = async ({ thenCopy = false }: { thenCopy?: boolean } = {}) => {
    // A button that loads gives the focus up, and a refusal would leave it on the page behind.
    keepFocus()
    setFinalizePending(true)
    setFinalizeError(null)
    try {
      const path = `/sales/offers/${offer.id}/finalize`
      const finalized = await api.post<SalesOfferRead>(path, undefined, {
        'If-Match': String(reviewed.current),
        ...finalizeKey.headers([path]),
      })
      finalizeKey.renew()
      if (thenCopy) {
        saved.current = finalized
        // The page's cache is left alone until the dialog is left: the page behind shows the
        // workspace only while the offer is a draft, so writing the saved offer now would close
        // this dialog before a refused copy could be said. Every way out of it after a refused
        // copy goes through `onFinalized` (`leave` below).
        setFinalizePending(false)
        await copySaved(finalized)
        return
      }
      onFinalized(finalized)
    } catch (err) {
      if (isStaleVersion(err)) {
        // Read again before it is said, so that «Neu erzeugen» builds and confirms the offer as it now is.
        await queryClient.invalidateQueries({ queryKey: ['sales-offer', offer.id] })
        setFinalizeError(t('offerWorkspace.generate.changedMeanwhile'))
      } else {
        setFinalizeError(apiRefusalText(t, err, 'offerWorkspace.generate.finalizeError'))
      }
    } finally {
      setFinalizePending(false)
    }
  }

  const marginPanel = (
    <Stack gap={4} p="xs" style={{ border: '1px dashed var(--mantine-color-red-4)', borderRadius: 6 }}>
      <Text size="xs" fw={700} c="red">
        {t('offerWorkspace.pricing.internalOnly')}
      </Text>
      <Group justify="space-between">
        <Text size="sm" c="dimmed">{t('offerWorkspace.pricing.costBasis')}</Text>
        <Text size="sm">{offer.costBasis != null ? formatCurrencyChf(Number(offer.costBasis)) : '—'}</Text>
      </Group>
      <Group justify="space-between">
        <Text size="sm" fw={600}>{t('offerWorkspace.pricing.margin')}</Text>
        <Text size="sm" fw={700}>{offer.margin != null ? formatCurrencyChf(Number(offer.margin)) : '—'}</Text>
      </Group>
      {offer.discountAmount != null && Number(offer.discountAmount) > 0 && (
        <Group justify="space-between">
          <Text size="sm" c="dimmed">{t('offerWorkspace.pricing.discountScope')}</Text>
          <Text size="sm">− {formatCurrencyChf(Number(offer.discountAmount))}</Text>
        </Group>
      )}
      <NegativeMarginNotice deal={offer} />
    </Stack>
  )

  // KAN-1700: held while it sends — the build, which writes a version of the document, and the confirm.
  const building = !document && !buildError
  // KAN-1564: after a refused copy the offer is saved: ✕ and Escape leave to it as «Zur Offerte» does.
  // `saved` also while its copy is still asked for (a dialog let go after 30 s without an answer).
  const leave = () => {
    const kept = savedUncopied ?? saved.current
    return kept ? onFinalized(kept) : onClose()
  }
  const hold = useHoldWhileSending({ opened, submitting: opened && (building || finalizePending || copyPending), onClose: leave })

  return (
    <Modal opened={opened} onClose={hold.close} closeButtonProps={hold.closeButtonProps} title={t('offerWorkspace.generate.title')} size={1280}>
      <Stack gap="md" ref={content} tabIndex={-1} data-autofocus style={{ outline: 'none' }}>
        {/* KAN-1328: also before the document is on screen, then in the panel beside it; it stops nothing (D-A-18). */}
        {!pdfUrl && <NegativeMarginNotice deal={offer} />}
        {building && (
          <Group gap="sm" role="status">
            <Loader size="sm" />
            <Text size="sm" c="dimmed">{t('offerWorkspace.generate.building')}</Text>
          </Group>
        )}

        {hold.noAnswer}

        {buildError && (
          <Stack gap="sm" align="flex-start">
            <Alert color="red">{buildError}</Alert>
            <Button onClick={rebuild}>{t('common.retry')}</Button>
          </Stack>
        )}

        {document && (
          <Stack gap="sm">
            {previewFailed ? (
              <Stack gap="sm" align="flex-start">
                <Alert color="red">{t('salesDocuments.previewError')}</Alert>
                <Button
                  onClick={() => {
                    keepFocus()
                    setPreviewRead((count) => count + 1)
                  }}
                >
                  {t('common.retry')}
                </Button>
              </Stack>
            ) : !pdfUrl ? (
              <Loader size="sm" />
            ) : (
              <DocumentPreview
                src={pdfUrl}
                title={[t('salesEnums.entityType.offer'), offer.offerNumber].filter(Boolean).join(' ')}
                correspondenceLanguage={document.correspondenceLanguage?.toUpperCase()}
                loadingLabel={t('common.loading')}
                marginPanel={marginPanel}
                minHeight={PREVIEW_HEIGHT}
              />
            )}
            {finalizeError && <Alert color="red">{finalizeError}</Alert>}
            {savedUncopied ? (
              <Group justify="space-between">
                <Button variant="default" disabled={copyPending} onClick={() => onFinalized(savedUncopied)}>
                  {t('offerWorkspace.generate.toSavedOffer')}
                </Button>
                <Button loading={copyPending} onClick={() => void copySaved(savedUncopied)}>
                  {t('offerWorkspace.generate.copyAgain')}
                </Button>
              </Group>
            ) : (
            <Group justify="space-between">
              <Button variant="default" disabled={finalizePending} onClick={rebuild}>
                {t('offerWorkspace.generate.regenerate')}
              </Button>
              {/* ADR-063: only a document that is on screen can be confirmed. */}
              {pdfUrl && (
                <Group gap="sm">
                  {onCopied && (
                    <Button variant="default" loading={finalizePending || copyPending} onClick={() => void confirm({ thenCopy: true })}>
                      {t('offerWorkspace.generate.confirmAndCopy')}
                    </Button>
                  )}
                  <Button loading={finalizePending} disabled={copyPending} onClick={() => void confirm()}>
                    {t('offerWorkspace.generate.confirm')}
                  </Button>
                </Group>
              )}
            </Group>
            )}
          </Stack>
        )}
      </Stack>
    </Modal>
  )
}
