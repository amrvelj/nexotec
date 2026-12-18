import { useTranslation } from 'react-i18next'
import { contactName } from '../../../shared/displayNames'
import { ContactPickerDialog } from '../../contact'

export interface ChosenContact {
  id: string
  label: string
}

interface ContactChooseDialogProps {
  opened: boolean
  title: string
  onClose: () => void
  onChosen: (contact: ChosenContact) => void
}

/**
 * «Which contact?» for the order's parties (KAN-810 criterion 1: the
 * ordering party, the invoice recipient and the driver are contacts found
 * by search) — the Contacts module's one picker (KAN-946), with its create
 * path. Whether a contact may be one of the order's parties («Gesperrt»,
 * merged) is the server's answer when the order is saved; this dialog
 * decides nothing.
 */
export function ContactChooseDialog({ opened, title, onClose, onChosen }: ContactChooseDialogProps) {
  const { t } = useTranslation()
  return (
    <ContactPickerDialog
      opened={opened}
      title={title}
      inputLabel={t('serviceOrder.overview.contactSearchLabel')}
      placeholder={t('serviceOrder.overview.contactSearchPlaceholder')}
      onClose={onClose}
      onChosen={(contact) => onChosen({ id: contact.id, label: contactName(contact) })}
    />
  )
}
