// KAN-1265 PR 14b (ruling zz): the customer's three tabs on the car page — «Übersicht», «Fotos & Inserat»
// (the photos only), «Technik & Ausstattung» — under the page's own ids, so the address keeps working when
// «Kundenansicht» is switched on or off; any other tab opens «Übersicht».
export const CUSTOMER_TABS = ['details', 'publishing', 'technical'] as const
export type CustomerTab = (typeof CUSTOMER_TABS)[number]

export function isCustomerTab(tab: string): tab is CustomerTab {
  return (CUSTOMER_TABS as readonly string[]).includes(tab)
}
