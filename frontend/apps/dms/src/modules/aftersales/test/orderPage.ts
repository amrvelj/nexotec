import { screen, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import i18n from '../../../i18n'
import type { OrderSectionId } from '../orderSections'

// The order page as a test reads it (KAN-1266): a button of the header and a section's own button
// can carry the same name, so a test says which one it means.

/** The order page's header, once the order is there. */
export async function orderHeader() {
  await screen.findAllByRole('region')
  return within(document.querySelector('[data-record-header]') as HTMLElement)
}

/** A section of the order page, opened where it is folded. */
export async function openSection(user: UserEvent, id: OrderSectionId) {
  const name = i18n.t(`serviceOrder.tabs.${id}`)
  const section = within(await screen.findByRole('region', { name }))
  const folded = section.queryByRole('button', { name, expanded: false })
  if (folded) await user.click(folded)
  return section
}
