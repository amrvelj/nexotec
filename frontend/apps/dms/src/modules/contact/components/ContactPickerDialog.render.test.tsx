// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { ContactAddressRead, ContactRead } from '../../../api/types'
import { ContactPickerDialog } from './ContactPickerDialog'

// KAN-946 (E2E 2026-12-03, «Pickers»): the Sales contact picker said «Keine Treffer» before a search
// had run, listed a hit without its locality, and had no create path, while the workshop's had one.
// One picker now serves both (§ The picker: one picker contract).

function address(postalCode: string, locality: string): ContactAddressRead {
  return { addressPostalCode: postalCode, addressLocality: locality, addressStreet: 'Weg', addressHouseNumber: '1' } as ContactAddressRead
}

const BERN = contact({ id: 'c-1', contactNumber: 'K-000001', firstName: 'Hans', lastName: 'Müller', address: address('3011', 'Bern') })
const THUN = contact({ id: 'c-2', contactNumber: 'K-000002', firstName: 'Hans', lastName: 'Müller', address: address('3600', 'Thun') })
const NO_ADDRESS = contact({ id: 'c-3', contactNumber: 'K-000003', firstName: 'Hans', lastName: 'Meier', address: null })

function install(items: ContactRead[]) {
  return installFakeBackend([
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false }) },
  ])
}

function renderPicker() {
  const onChosen = vi.fn()
  renderWithProviders(
    <ContactPickerDialog opened title="Kontakt suchen" inputLabel="Kontakt suchen" onClose={() => {}} onChosen={onChosen} />,
  )
  return { onChosen }
}

describe('the one contact picker (KAN-946)', () => {
  it('asks for a search term while nothing is typed, never «Keine Treffer»', async () => {
    const backend = install([BERN])
    renderPicker()
    expect(await screen.findByText(i18n.t('common.typeToSearch'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('common.noMatches'))).not.toBeInTheDocument()
    expect(backend.callsTo(/^\/contacts$/, 'GET')).toHaveLength(0)
  })

  it('says «Keine Treffer» only once the search has answered with none, not while the term waits for it', async () => {
    const user = userEvent.setup()
    install([])
    renderPicker()
    await user.type(await screen.findByRole('textbox', { name: 'Kontakt suchen' }), 'Zz')
    // Typed, the search not yet sent (the 250 ms pause): no verdict yet.
    expect(screen.queryByText(i18n.t('common.noMatches'))).not.toBeInTheDocument()
    expect(await screen.findByText(i18n.t('common.noMatches'))).toBeInTheDocument()
  })

  it('names each hit’s locality, so two of the same name are told apart; a contact without an address shows none', async () => {
    const user = userEvent.setup()
    install([BERN, THUN, NO_ADDRESS])
    renderPicker()
    await user.type(await screen.findByRole('textbox', { name: 'Kontakt suchen' }), 'Hans')
    const options = await screen.findAllByRole('option')
    expect(options.map((option) => option.textContent)).toEqual([
      expect.stringContaining('3011 Bern'),
      expect.stringContaining('3600 Thun'),
      expect.not.stringMatching(/\d{4} /),
    ])
    expect(options[0]).toHaveTextContent('K-000001')
    expect(options[0]).toHaveTextContent('Hans Müller')
  })

  it('shows the phone beside the locality: the mobile, else the landline, else the work number (KAN-1331)', async () => {
    const user = userEvent.setup()
    install([
      { ...BERN, phoneMobile: '+41791234567', phoneLandline: '+41311234567' },
      { ...THUN, phoneLandline: '+41331234567', phoneWork: '+41337654321' },
      { ...NO_ADDRESS, phoneWork: '+41441234567' },
    ] as ContactRead[])
    renderPicker()
    await user.type(await screen.findByRole('textbox', { name: 'Kontakt suchen' }), 'Hans')
    const options = await screen.findAllByRole('option')
    expect(options[0]).toHaveTextContent('3011 Bern · +41791234567')
    expect(options[0]).not.toHaveTextContent('+41311234567')
    expect(options[1]).toHaveTextContent('3600 Thun · +41331234567')
    expect(options[2]).toHaveTextContent('+41441234567')
    expect(options[2]).not.toHaveTextContent('·')
  })

  it('hands back the contact picked', async () => {
    const user = userEvent.setup()
    install([BERN, THUN])
    const { onChosen } = renderPicker()
    await user.type(await screen.findByRole('textbox', { name: 'Kontakt suchen' }), 'Hans')
    await user.click(await screen.findByRole('option', { name: /3600 Thun/ }))
    await waitFor(() => expect(onChosen).toHaveBeenCalledWith(expect.objectContaining({ id: 'c-2' })))
  })

  it('offers the create path inside, opening the Contacts module’s own dialog', async () => {
    const user = userEvent.setup()
    install([])
    renderPicker()
    await user.click(await screen.findByRole('button', { name: i18n.t('contactsList.newContact') }))
    expect(await screen.findByRole('dialog', { name: i18n.t('contactCreate.title') })).toBeInTheDocument()
  })
})
