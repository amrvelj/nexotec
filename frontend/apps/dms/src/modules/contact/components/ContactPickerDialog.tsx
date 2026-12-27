import { useEffect, useState } from 'react'
import { Modal } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Picker, type PickerRow } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { ContactPage, ContactRead } from '../../../api/types'
import { contactName } from '../../../shared/displayNames'
import { ContactCreateDialog } from './ContactCreateDialog'

/** How many contacts a search lists: a short ranked list to recognise the row in (§ The picker). */
const PICKER_LIMIT = 10

interface ContactPickerDialogProps {
  opened: boolean
  /** The dialog's title, translated by the caller: «Kontakt suchen», «Auftraggeber wählen». */
  title: string
  /** The search field's accessible name and placeholder, translated by the caller. */
  inputLabel: string
  placeholder?: string
  onClose: () => void
  /** The contact found or just created. Whether it may take the role it is picked for («Gesperrt»,
   * merged) is the server's answer when the caller saves; the picker decides nothing. */
  onChosen: (contact: ContactRead) => void
}

/** A row of the picker: the contact number, the name, and the locality of its address and the phone
 * (the one the Contacts list shows first), so two «Hans Müller» are told apart (§ The picker:
 * «recognise the row»; KAN-1331). */
function contactPickerRow(contact: ContactRead): PickerRow {
  const address = contact.address
  const locality = address ? [address.addressPostalCode, address.addressLocality].filter(Boolean).join(' ') : ''
  const phone = contact.phoneMobile ?? contact.phoneLandline ?? contact.phoneWork
  const sublabel = [locality, phone].filter(Boolean).join(' · ')
  return { id: contact.id, identifier: contact.contactNumber, label: contactName(contact), sublabel: sublabel || undefined }
}

/**
 * «Which contact?» — the one contact picker (KAN-946, § The picker: one picker contract). The kit's
 * Picker over `GET /v1/contacts?q=` (the group's register, ADR-014): it asks for a search term while
 * nothing is typed, says «Keine Treffer» only once a search has answered with none (never while the
 * typed term waits for its search), lists each hit with its locality and phone, and offers the create path,
 * which opens the Contacts module's own dialog — never a thinner copy. Used by the deal workspace's
 * buyer and the workshop order's parties.
 */
export function ContactPickerDialog({ opened, title, inputLabel, placeholder, onClose, onChosen }: ContactPickerDialogProps) {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [debouncedQuery] = useDebouncedValue(query, 250)
  const [createOpen, setCreateOpen] = useState(false)
  const term = debouncedQuery.trim()

  useEffect(() => {
    if (opened) setQuery('')
  }, [opened])

  const search = useQuery({
    queryKey: ['contact-picker-search', term],
    queryFn: () => api.get<ContactPage>(`/contacts?${new URLSearchParams({ q: term, limit: String(PICKER_LIMIT) }).toString()}`),
    enabled: opened && term.length > 0,
  })

  const typed = query.trim()
  // The typed term has not reached its search yet (the debounce), or its search is on the way: the
  // picker shows that it is searching, not «Keine Treffer» for a search that has not run.
  const searching = (typed !== '' && typed !== term) || search.isFetching
  const rows = typed === '' ? [] : (search.data?.items ?? []).map(contactPickerRow)

  return (
    <>
      {/* KAN-1653: the picker stays open beneath «Neuer Kontakt». Closed for it, the picker gave the
          focus back to the page behind both dialogs; Escape is the front dialog's alone. */}
      <Modal opened={opened} onClose={onClose} title={title} closeOnEscape={!createOpen}>
        <Picker
          rows={rows}
          query={query}
          onQueryChange={setQuery}
          onSelect={(row) => {
            const contact = search.data?.items.find((item) => item.id === row.id)
            if (contact) onChosen(contact)
          }}
          loading={searching}
          inputLabel={inputLabel}
          placeholder={placeholder ?? inputLabel}
          promptLabel={t('common.typeToSearch')}
          emptyLabel={search.isError ? t('common.searchFailed') : t('common.noMatches')}
          onCreateNew={() => setCreateOpen(true)}
          createLabel={t('contactsList.newContact')}
        />
      </Modal>
      <ContactCreateDialog
        opened={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={(contact) => {
          setCreateOpen(false)
          onChosen(contact)
        }}
      />
    </>
  )
}
