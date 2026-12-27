// @vitest-environment jsdom
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MantineProvider } from '@mantine/core'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { testTheme } from '../../../test/testTheme'
import { ServiceOrderCreateDialog } from './ServiceOrderCreateDialog'

// KAN-1653 (3): the contact was chosen in a dialog «Neuer Auftrag» closed itself for. Mantine gives the
// focus back 10 ms after a dialog closes, so it left the front dialog for the page behind both; and
// afterwards the «Ändern» it came from was a new button without it.

const EMPTY_PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }
const CONTACT = { id: 'contact-9', contactNumber: 'K-000009', contactType: 'private', firstName: 'Marta', lastName: 'Croci', companyName: null }
const VEHICLE = { id: 'vehicle-1', vin: 'W1KBMRB80MN6DTN3X', vehicleNumber: 'F-000123', currentPlate: 'AG 525440', version: 1 }

type User = ReturnType<typeof userEvent.setup>

function install() {
  return installFakeBackend([
    { method: 'GET', match: /^\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [{ id: 'loc-1', name: 'Aarau' }] }) },
    { method: 'GET', match: /^\/vehicle-mdm\/search$/, handler: () => ({ resolved: VEHICLE, pickerCandidates: [], filtered: EMPTY_PAGE }) },
    { method: 'GET', match: /^\/service-orders\/(car-in-house|known-cars)$/, handler: () => [] },
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ ...EMPTY_PAGE, items: [CONTACT], total: 1 }) },
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'GET',
      match: /^\/vehicle-mdm\/vehicle-1\/party-roles$/,
      handler: () => [{ id: 'p-2', vehicleId: 'vehicle-1', contactId: 'contact-1k', role: 'keeper', effectiveFrom: '2025-01-01T00:00:00Z', effectiveTo: null, displayName: 'Reto Wyss' }],
    },
  ])
}

const onClose = vi.fn()

/** As on the list of orders: the dialog opens from a button on the page behind it. The dialogs open and
 * close as in the browser, with their transition — the harness draws them at once (`env="test"`), so a
 * dialog's own field took the focus before Mantine had noted where it came from. */
function Page() {
  const [opened, setOpened] = useState(false)
  return (
    <MantineProvider theme={testTheme} withCssVariables={false} withGlobalClasses={false}>
      <button type="button" onClick={() => setOpened(true)}>open the order dialog</button>
      <ServiceOrderCreateDialog opened={opened} onClose={() => { onClose(); setOpened(false) }} onCreated={() => {}} />
    </MantineProvider>
  )
}

const roleTitle = (role: string) => i18n.t('serviceOrder.overview.changeTitle', { role: i18n.t(`serviceOrder.overview.${role}`) })
const orderDialog = () => screen.getByRole('dialog', { name: i18n.t('serviceOrders.create.title') })
const change = (role: string) => within(orderDialog()).getByRole('button', { name: roleTitle(role) })
const search = () => screen.findByRole('textbox', { name: i18n.t('serviceOrder.overview.contactSearchLabel') })
/** Past the dialogs' transitions (200 ms) and Mantine's focus return (10 ms). */
const settled = () => new Promise((resolve) => setTimeout(resolve, 400))

/** «Neuer Auftrag» with its car, then «Ändern» of `role`: the contact dialog in front. */
async function chooseContactFor(user: User, role: string) {
  onClose.mockClear()
  install()
  renderWithProviders(<Page />)
  await user.click(screen.getByRole('button', { name: 'open the order dialog' }))
  await user.type(await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') }), 'AG 525440')
  await user.click(await screen.findByRole('option', { name: /AG 525440/ }))
  await waitFor(() => expect(screen.getByTestId('head-contact')).toHaveTextContent('Reto Wyss'))
  await user.click(change(role))
  return screen.findByRole('dialog', { name: roleTitle(role) })
}

describe('«Neuer Auftrag»: the focus while a contact is chosen (KAN-1653)', () => {
  it.each(['contact', 'invoiceRecipient', 'driver'])('%s: the focus is in the front dialog, and back on its «Ändern» once chosen', async (role) => {
    const user = userEvent.setup()
    const front = await chooseContactFor(user, role)
    await settled()
    expect(await search()).toHaveFocus()
    expect(front).toContainElement(document.activeElement as HTMLElement)

    // What is typed lands in the front dialog, without a click into it first.
    await user.keyboard('Croci')
    expect(await search()).toHaveValue('Croci')
    await user.click(await screen.findByRole('option', { name: /Marta Croci/ }))

    await waitFor(() => expect(screen.getByTestId(`head-${role}`)).toHaveTextContent('Marta Croci'))
    await waitFor(() => expect(change(role)).toHaveFocus())
    await settled()
    expect(change(role)).toHaveFocus()
  })

  it('cancelled with Escape: only the front dialog closes, and the focus is back on «Ändern»', async () => {
    const user = userEvent.setup()
    await chooseContactFor(user, 'driver')
    await settled()
    await user.keyboard('{Escape}')

    await waitFor(() => expect(screen.queryByRole('dialog', { name: roleTitle('driver') })).not.toBeInTheDocument())
    await settled()
    expect(onClose).not.toHaveBeenCalled()
    expect(change('driver')).toHaveFocus()
    // The next one is the order dialog's own, as ever.
    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('«Neuer Kontakt» from the search: the focus is in it, and back in the search when it is cancelled', async () => {
    const user = userEvent.setup()
    await chooseContactFor(user, 'contact')
    await settled()
    await user.click(screen.getByRole('button', { name: i18n.t('contactsList.newContact') }))
    const create = await screen.findByRole('dialog', { name: i18n.t('contactCreate.title') })
    await settled()
    expect(create).toContainElement(document.activeElement as HTMLElement)

    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog', { name: i18n.t('contactCreate.title') })).not.toBeInTheDocument())
    await settled()
    const front = screen.getByRole('dialog', { name: roleTitle('contact') })
    expect(front).toContainElement(document.activeElement as HTMLElement)
  })
})
