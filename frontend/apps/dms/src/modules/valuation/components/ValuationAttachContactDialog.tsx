import { useEffect, useState } from 'react'
import { Button, Group, Modal, Stack, Text } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Picker, useHoldWhileSending, type PickerRow } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { ContactCreateDialog } from '../../contact'
import type { ContactPage, ContactRead, ValuationRead } from '../../../api/types'
import { apiRefusalText } from '../../../shared/apiRefusal'

interface ValuationAttachContactDialogProps {
  opened: boolean
  onClose: () => void
  valuation: Pick<ValuationRead, 'id' | 'version' | 'valuationNumber'>
  onSaved: (updated: ValuationRead) => void
}

function contactName(contact: Pick<ContactRead, 'companyName' | 'firstName' | 'lastName'>): string {
  return contact.companyName ?? [contact.firstName, contact.lastName].filter(Boolean).join(' ')
}

/**
 * KAN-928 — «Kontakt zuordnen», the ONLY place the SPA calls
 * `POST /v1/valuations/{id}/contact`: a walk-in's valuation, made without a
 * contact, gets its contact — picked from the search or captured new — so
 * «Offerte aus dieser Bewertung erstellen» then opens the offer with that
 * contact and the trade-in. The server resolves the label and refuses a
 * do-not-contact or merged contact as on the offer; a refusal is said here,
 * in the UI language, and the dialog stays open (ADR-035).
 */
export function ValuationAttachContactDialog({ opened, onClose, valuation, onSaved }: ValuationAttachContactDialogProps) {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const [createOpen, setCreateOpen] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  // KAN-266: a retried attach replays the first answer instead of a 409.
  const idempotency = useIdempotencyKey()

  useEffect(() => {
    if (opened) {
      setQuery('')
      setSubmitError(null)
      idempotency.renew()
    }
  }, [opened, idempotency])

  const search = useQuery({
    queryKey: ['contact-search', debouncedQuery],
    queryFn: () => api.get<ContactPage>(`/contacts?q=${encodeURIComponent(debouncedQuery)}&limit=10`),
    enabled: opened && debouncedQuery.length > 0,
  })

  const attach = async (contactId: string) => {
    if (submitting) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      const path = `/valuations/${valuation.id}/contact`
      const body = { contactId }
      const updated = await api.post<ValuationRead>(path, body, {
        'If-Match': String(valuation.version),
        ...idempotency.headers([path, body]),
      })
      idempotency.renew()
      onSaved(updated)
      onClose()
    } catch (err) {
      setSubmitError(apiRefusalText(t, err, 'valuationDetail.attachContactDialog.failed'))
    } finally {
      setSubmitting(false)
    }
  }

  // KAN-1700: closed while it sends, a refused contact looked as if it had been given.
  const shown = opened && !createOpen
  const hold = useHoldWhileSending({ opened: shown, submitting, onClose })

  return (
    <>
      <Modal opened={shown} onClose={hold.close} closeButtonProps={hold.closeButtonProps} title={t('valuationDetail.attachContactDialog.title')}>
        <Stack gap="sm">
          <Text size="sm">{t('valuationDetail.attachContactDialog.body', { number: valuation.valuationNumber })}</Text>
          <Picker
            rows={(search.data?.items ?? []).map(
              (c: ContactRead): PickerRow => ({ id: c.id, identifier: c.contactNumber, label: contactName(c) })
            )}
            query={query}
            onQueryChange={setQuery}
            onSelect={(row) => void attach(row.id)}
            loading={search.isFetching || submitting}
            placeholder={t('valuationDetail.attachContactDialog.search')}
            emptyLabel={t('common.noMatches')}
            onCreateNew={() => setCreateOpen(true)}
            createLabel={t('valuationDetail.attachContactDialog.createContact')}
          />
          {submitError && (
            <Text size="xs" c="red" role="alert">
              {submitError}
            </Text>
          )}
          {hold.noAnswer}
          <Group justify="flex-end">
            <Button variant="default" size="xs" onClick={hold.close} disabled={hold.stillSubmitting}>
              {t('valuationDetail.attachContactDialog.cancel')}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <ContactCreateDialog
        opened={opened && createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(contact) => {
          setCreateOpen(false)
          void attach(contact.id)
        }}
      />
    </>
  )
}
