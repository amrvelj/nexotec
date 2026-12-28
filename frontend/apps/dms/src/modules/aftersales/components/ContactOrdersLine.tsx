import { Anchor, Text } from '@mantine/core'
import { semantic } from '@nexotec/ui-kit'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ApiError, api } from '../../../api/client'
import type { ContactOrderCounts } from '../../../api/types'
import { useReadsScreen } from '../../../auth/useReadsScreen'
import { formatNumber } from '../../../shared/format'
import { retryUnlessRefused } from '../../../shared/refusal'
import { contactOrdersHref, type ContactOrders } from '../contactOrders'

/** A refusal is final: the line is simply not there (ADR-104). */
const isQuiet = (error: unknown) => error instanceof ApiError && (error.status === 403 || error.status === 404)

export interface ContactOrdersLineProps {
  contactId: string
  /** Every contact on the screen that has such a line (at most fifty): with the same list in each, all
   * lines share one request. Omitted: this contact alone. */
  contactIds?: string[]
  /** Names the contact in the line, where the place around it does not. */
  name?: string
  /** On an order's page: that order. The line then speaks of the contact's other orders. */
  exceptOrderId?: string
  /** Says that the numbers are this Betrieb's, where the page around it is the group's. */
  saysBusiness?: boolean
  /** The numbers open the list in a new tab, where leaving would lose what was typed. */
  newTab?: boolean
  mt?: number
}

/**
 * KAN-1668: «Werkstattaufträge: 1 offen · 6 erledigt» — how many workshop orders of this Betrieb name the
 * contact, each number above zero a link to the list «Aufträge» with these orders. For a user who does
 * not read workshop orders, or in a Betrieb without the workshop, there is no line and no request: never
 * a zero for somebody who may not know. While the numbers are read the line keeps its height; a read
 * that failed leaves nothing.
 */
export function ContactOrdersLine({ contactId, contactIds = [contactId], name, exceptOrderId, saysBusiness, newTab, mt }: ContactOrdersLineProps) {
  const { t } = useTranslation()
  const readsOrders = useReadsScreen('/aftersales')
  const asked = [...new Set(contactIds)].sort()
  const counts = useQuery({
    // Under 'service-orders', so what refreshes the list refreshes the numbers.
    queryKey: ['service-orders', 'contact-counts', asked, exceptOrderId ?? null],
    queryFn: () => {
      const params = new URLSearchParams(asked.map((id) => ['contactId', id]))
      if (exceptOrderId) params.set('exceptOrderId', exceptOrderId)
      return api.get<ContactOrderCounts[]>(`/service-orders/contact-counts?${params.toString()}`)
    },
    enabled: readsOrders,
    retry: (failureCount, error) => !isQuiet(error) && retryUnlessRefused(failureCount, error),
  })
  if (!readsOrders || counts.isError) return null
  if (counts.isPending) {
    return (
      <Text component="div" size="sm" mt={mt} aria-hidden="true">
        {'\u00a0'}
      </Text>
    )
  }
  const found = counts.data.find((entry) => entry.contactId === contactId)
  if (!found) return null

  const others = exceptOrderId !== undefined
  const label = name ? t(others ? 'contactOrders.othersOf' : 'contactOrders.of', { name }) : t('contactOrders.label')
  const number = (orders: ContactOrders) => {
    const text = t(`contactOrders.${orders}`, { count: found[orders], number: formatNumber(found[orders]) })
    if (found[orders] === 0) return text
    return (
      <Anchor
        component={Link}
        to={contactOrdersHref(contactId, orders)}
        inherit
        fw={orders === 'open' ? 700 : 600}
        c={orders === 'open' ? semantic.warning.ink : undefined}
        underline="always"
        {...(newTab ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
      >
        {text}
      </Anchor>
    )
  }
  return (
    <Text component="div" size="sm" c="dimmed" mt={mt} data-testid="contact-orders">
      {label}{' '}
      {found.open + found.done === 0 ? (
        t(others ? 'contactOrders.noOthers' : 'contactOrders.none')
      ) : (
        <>
          {number('open')} · {number('done')}
          {saysBusiness && ` · ${t('contactOrders.inThisBusiness')}`}
        </>
      )}
    </Text>
  )
}
