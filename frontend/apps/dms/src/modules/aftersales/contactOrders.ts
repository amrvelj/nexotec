/** KAN-1668: a contact's open or done workshop orders, as the list «Aufträge» and its address name them. */
export const CONTACT_ORDERS = ['open', 'done'] as const
export type ContactOrders = (typeof CONTACT_ORDERS)[number]

export const isContactOrders = (value: string | null): value is ContactOrders =>
  (CONTACT_ORDERS as readonly (string | null)[]).includes(value)

/** The list narrowed to the orders a contact's number counts. */
export const contactOrdersHref = (contactId: string, orders: ContactOrders) =>
  `/aftersales?${new URLSearchParams({ contactId, contactOrders: orders }).toString()}`
