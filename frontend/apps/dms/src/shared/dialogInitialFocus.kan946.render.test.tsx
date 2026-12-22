// @vitest-environment jsdom
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Modal, TextInput } from '@mantine/core'
import { Picker } from '@nexotec/ui-kit'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend } from '../test/fakeBackend'
import { ContactCreateDialog } from '../modules/contact/components/ContactCreateDialog'
import { ServiceOrderCreateDialog } from '../modules/aftersales/components/ServiceOrderCreateDialog'
import { ContactChooseDialog } from '../modules/aftersales/components/ContactChooseDialog'

// KAN-946 (2): staging's E2E found «Neuer Kontakt», «Neuer Auftrag» and «Kontakt suchen» opening
// with the focus on the dialog's close button. A dialog opens on its first field (or, with no field,
// its first choice); the close button stays reachable by Shift+Tab. The app mounts the kit's
// `DialogInitialFocus` once (`OverlayCloseLabel`), and the kit's `Picker` marks its search
// `data-autofocus`, so every dialog follows without a marker of its own.

const EMPTY_PAGE = { items: [], nextCursor: null, total: 0, totalIsEstimate: false }

function closeButton(): HTMLElement {
  return screen.getByRole('button', { name: i18n.t('common.overlay.close') })
}

/** Opens like a user does: the focus starts on the button outside the dialog. */
function Opener({ children }: { children: (opened: boolean, close: () => void) => React.ReactNode }) {
  const [opened, setOpened] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpened(true)}>
        open
      </button>
      {children(opened, () => setOpened(false))}
    </>
  )
}

async function open(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('button', { name: 'open' }))
  return screen.findByRole('dialog')
}

describe('a dialog opens on its first field, never on its close button (KAN-946)', () => {
  // KAN-1308: the form is one page; the type is a choice above the fields, not where the dialog opens.
  it('«Neuer Kontakt» opens on its first field, a person\'s salutation', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) }])
    renderWithProviders(
      <Opener>{(opened, close) => <ContactCreateDialog opened={opened} onClose={close} onCreated={() => {}} />}</Opener>,
    )
    const dialog = await open(user)
    const salutation = within(dialog).getByRole('textbox', { name: i18n.t('contactCreate.fields.salutation') })
    await waitFor(() => expect(document.activeElement).toBe(salutation))
    expect(within(dialog).getByRole('radio', { name: i18n.t('contactCreate.type.individual.label') })).toBeChecked()
    expect(document.activeElement).not.toBe(closeButton())
  })

  it('«Neuer Kontakt» with a preset type opens on that type\'s first field, a company\'s name', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) }])
    renderWithProviders(
      <Opener>
        {(opened, close) => (
          <ContactCreateDialog opened={opened} onClose={close} onCreated={() => {}} initialContactType="business" />
        )}
      </Opener>,
    )
    const dialog = await open(user)
    const companyName = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('contactCreate.fields.companyName')) })
    await waitFor(() => expect(document.activeElement).toBe(companyName))
    expect(within(dialog).getByRole('radio', { name: i18n.t('contactCreate.type.business.label') })).toBeChecked()
    // The first field of the form: only the type choice's radios stand before it.
    const fields = dialog.querySelectorAll('input:not([type="hidden"]):not([type="radio"]), textarea')
    expect(fields[0]).toBe(companyName)
    expect(document.activeElement).not.toBe(closeButton())
  })

  it('«Neuer Auftrag» opens in its search, «Kontrollschild, Kontakt, VIN, Marke oder Modell»', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [] }) },
      { method: 'GET', match: /^\/dealerships\/[^/]+\/locations$/, handler: () => ({ items: [] }) },
      { method: 'GET', match: /^\/contacts$/, handler: () => EMPTY_PAGE },
    ])
    renderWithProviders(
      <Opener>{(opened, close) => <ServiceOrderCreateDialog opened={opened} onClose={close} onCreated={() => {}} />}</Opener>,
    )
    await open(user)
    const search = await screen.findByRole('textbox', { name: i18n.t('serviceOrders.create.searchLabel') })
    await waitFor(() => expect(document.activeElement).toBe(search))
  })

  it('«Kontakt suchen» (the kit Picker in a dialog) opens in the search', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ method: 'GET', match: /^\/contacts$/, handler: () => EMPTY_PAGE }])
    renderWithProviders(
      <Opener>
        {(opened, close) => (
          <ContactChooseDialog opened={opened} onClose={close} onChosen={() => {}} title={i18n.t('serviceOrder.contactSearchLabel')} />
        )}
      </Opener>,
    )
    const dialog = await open(user)
    const search = within(dialog).getByRole('textbox')
    await waitFor(() => expect(document.activeElement).toBe(search))
  })

  it('a plain dialog with a Picker and no marker of its own opens in the search (Sales «Kontakt suchen»)', async () => {
    const user = userEvent.setup()
    installFakeBackend([])
    renderWithProviders(
      <Opener>
        {(opened, close) => (
          <Modal opened={opened} onClose={close} title={i18n.t('offerWorkspace.contact.search')}>
            <Picker rows={[]} query="" onQueryChange={() => {}} onSelect={() => {}} placeholder={i18n.t('offerWorkspace.contact.search')} emptyLabel="–" />
          </Modal>
        )}
      </Opener>,
    )
    await open(user)
    const search = screen.getByPlaceholderText(i18n.t('offerWorkspace.contact.search'))
    await waitFor(() => expect(document.activeElement).toBe(search))
  })

  it('keeps the close button reachable: Shift+Tab from the first field reaches it and it stays', async () => {
    const user = userEvent.setup()
    installFakeBackend([])
    renderWithProviders(
      <Opener>
        {(opened, close) => (
          <Modal opened={opened} onClose={close} title="Dialog">
            <TextInput label="Erstes Feld" />
          </Modal>
        )}
      </Opener>,
    )
    await open(user)
    const field = screen.getByRole('textbox', { name: 'Erstes Feld' })
    await waitFor(() => expect(document.activeElement).toBe(field))
    await user.tab({ shift: true })
    expect(document.activeElement).toBe(closeButton())
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(document.activeElement).toBe(closeButton())
  })
})
