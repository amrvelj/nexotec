import type { GridFilterChip } from '@nexotec/ui-kit'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../api/client'
import type { ContactRead } from '../../api/types'
import { contactName } from '../../shared/displayNames'
import type { SearchParamsPatch } from '../../shared/useSearchParamsPatch'
import { isContactOrders } from './contactOrders'

const NOT_NARROWED: SearchParamsPatch = { contactId: null, contactOrders: null }

/**
 * KAN-1668: the list «Aufträge» narrowed to one contact's orders, as a contact's number opens it. The
 * address holds it (`contactId`, `contactOrders`), so it can be reloaded and sent on; like the search
 * text it belongs to no saved view. It is no grid filter: its chip has no editor, only its ✕. The
 * contact's name is read by the id; until it is there, or when it cannot be read, the chip says
 * «Kontakt» alone and can be removed all the same.
 */
export function useContactOrdersFilter(searchParams: URLSearchParams, patch: (changes: SearchParamsPatch) => void) {
  const { t } = useTranslation()
  const contactId = searchParams.get('contactId')
  const asked = searchParams.get('contactOrders')
  const orders = contactId && isContactOrders(asked) ? asked : null
  const contact = useQuery({
    queryKey: ['contact', contactId],
    queryFn: () => api.get<ContactRead>(`/contacts/${contactId}`),
    enabled: Boolean(contactId),
  })
  const name = contact.data ? contactName(contact.data) : ''
  const clear = () => patch(NOT_NARROWED)
  const chip: GridFilterChip | null = contactId
    ? {
        fieldId: 'contactOrders',
        field: t('contactOrders.filter.field'),
        label: t(`contactOrders.filter.${name ? 'named' : 'unnamed'}.${orders ?? 'all'}`, { name }),
        editable: false,
        onRemove: clear,
      }
    : null
  return { contactId, orders, chip, clear }
}
