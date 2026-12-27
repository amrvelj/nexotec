import { useState } from 'react'
import { Modal } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useHoldWhileSending } from '@nexotec/ui-kit'
import { ContactCreateFlow } from './ContactCreateFlow'
import type { ContactRole, ContactRead, ContactType } from '../../../api/types'

export interface ContactCreateDialogProps {
  opened: boolean
  onClose: () => void
  onCreated: (contact: ContactRead) => void
  /** FR-04 / FR-20: "open this contact instead" from the live duplicate
   * panel. Omit where there is nowhere sensible to navigate to. */
  onOpenExisting?: (contactId: string) => void
  initialContactType?: ContactType
  /** KAN-465: the roles the new contact starts with, as a list or by contact type (the car page's purchase: KAN-1262). */
  initialRoles?: ContactRole[] | ((contactType: ContactType) => ContactRole[])
}

/**
 * FR-05 / FR-20 / UI/UX §Forms: "Creating a record uses a DIALOG … Sales
 * opens THIS dialog, not a thinner copy of it." The one create-contact
 * surface — a plain Mantine Modal wrapping {@link ContactCreateFlow},
 * whose ui-kit `Wizard` owns the footer (cancel, create) and the error slot;
 * the form is one page (KAN-1308), so the wizard has one step and no step
 * line. ui-kit `FormDialog` is not used: its `lg` cap is narrower than the
 * channel rows need (KAN-951, below).
 *
 * `#/contacts` opens this over the list; `/contacts/new` renders it via
 * ContactCreatePage for a pasted or bookmarked link; Sales' offer
 * workspace and the valuation create dialog mount the same component.
 */
export function ContactCreateDialog({ opened, onClose, onCreated, onOpenExisting, initialContactType, initialRoles }: ContactCreateDialogProps) {
  const { t } = useTranslation()
  // KAN-1700: the flow sends, this Modal is left: held with it. The wizard inside holds its own
  // «Abbrechen» and says when no answer came.
  const [submitting, setSubmitting] = useState(false)
  const hold = useHoldWhileSending({ opened, submitting, onClose })

  return (
    // KAN-951: «xl», so a channel row keeps its one-line column template
    // (KAN-460, about 704 px at the compact phone editor); at «lg» (620 px)
    // the rows stacked and «Einwilligung» and the row menu fell to a second line.
    <Modal opened={opened} onClose={hold.close} closeButtonProps={hold.closeButtonProps} title={t('contactCreate.title')} size="xl">
      <ContactCreateFlow
        onSuccess={onCreated}
        onCancel={hold.close}
        onSubmitting={setSubmitting}
        onOpenExisting={onOpenExisting}
        initialContactType={initialContactType}
        initialRoles={initialRoles}
      />
    </Modal>
  )
}
