// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, type FakeRoute } from '../test/fakeBackend'
import { isCreateRequest } from '../shared/createRequest'
import { NewMenu } from './NewMenu'

// KAN-1259 (ADR-380 (1); Anto, 2026-12-10): «+ Neu» in the top bar opens grouped choices; each
// opens the same create flow as its list's button; a choice is left out for a role without its
// write row or a Betrieb without its module, a group with none left too.

const session = (writableCapabilities: string[]): FakeRoute => ({
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: { id: 'user-1', firstName: 'Test', lastName: 'User', email: 'test@example.ch', accessRoles: [] },
    activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
    memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
    entitlements: ['sales', 'aftersales'],
    writableCapabilities,
  }),
})

function Where() {
  const location = useLocation()
  return <output data-testid="where">{`${location.pathname}${isCreateRequest(location.state) ? ' +create' : ''}`}</output>
}

function renderMenu(entitlements: string[], capabilities: string[] = ALL_GATED_CAPABILITIES) {
  installFakeBackend([session(capabilities)])
  return renderWithProviders(
    <>
      <NewMenu entitlements={entitlements} />
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </>,
    { route: '/dashboard' },
  )
}

const button = () => screen.findByRole('button', { name: i18n.t('shell.newMenu.button') })
const group = (key: string) => i18n.t(`shell.newMenu.groups.${key}`)
const choice = (key: string) => i18n.t(`shell.newMenu.choices.${key}`)

afterEach(() => cleanup())

describe('NewMenu — «+ Neu» (KAN-1259)', () => {
  it('opens three groups with their choices, in order, and no «Aufgabe»', async () => {
    const user = userEvent.setup()
    renderMenu(['sales', 'aftersales'])
    await waitFor(async () => {
      await user.click(await button())
      expect(screen.getByRole('menu')).toBeInTheDocument()
    })
    const menu = screen.getByRole('menu')
    expect(within(menu).getAllByText(/./, { selector: '.mantine-Menu-label' }).map((n) => n.textContent)).toEqual([
      group('sales'),
      group('vehiclesAndContacts'),
      group('work'),
    ])
    expect(within(menu).getAllByRole('menuitem').map((n) => n.textContent)).toEqual([
      choice('offer'),
      choice('valuation'),
      choice('stockVehicle'),
      choice('contact'),
      choice('serviceOrder'),
    ])
  })

  it('navigates to the create screen, or to the list asking it to open its own flow', async () => {
    const user = userEvent.setup()
    renderMenu(['sales', 'aftersales'])
    const pick = async (key: string) => {
      await waitFor(async () => {
        await user.click(await button())
        expect(screen.getByRole('menu')).toBeInTheDocument()
      })
      await user.click(screen.getByRole('menuitem', { name: choice(key) }))
      // It closes on a choice.
      await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument())
      return screen.getByTestId('where').textContent
    }
    expect(await pick('offer')).toBe('/sales/offers/new')
    expect(await pick('valuation')).toBe('/valuations +create')
    expect(await pick('stockVehicle')).toBe('/stock +create')
    expect(await pick('contact')).toBe('/contacts/new')
    expect(await pick('serviceOrder')).toBe('/aftersales +create')
  })

  it('leaves out a choice the role may not write, and a group with no choice left', async () => {
    const user = userEvent.setup()
    renderMenu(
      ['sales', 'aftersales'],
      ALL_GATED_CAPABILITIES.filter((c) => !['sales_offers', 'valuations', 'contacts'].includes(c)),
    )
    await waitFor(async () => {
      await user.click(await button())
      expect(screen.getByRole('menu')).toBeInTheDocument()
    })
    const menu = screen.getByRole('menu')
    expect(within(menu).queryByText(group('sales'))).not.toBeInTheDocument()
    expect(within(menu).getAllByRole('menuitem').map((n) => n.textContent)).toEqual([choice('stockVehicle'), choice('serviceOrder')])
  })

  it('leaves out a module the Betrieb is not licensed for: a workshop sees contact and workshop order only', async () => {
    const user = userEvent.setup()
    renderMenu(['aftersales'])
    await waitFor(async () => {
      await user.click(await button())
      expect(screen.getByRole('menu')).toBeInTheDocument()
    })
    const menu = screen.getByRole('menu')
    expect(within(menu).getAllByRole('menuitem').map((n) => n.textContent)).toEqual([choice('contact'), choice('serviceOrder')])
    expect(within(menu).queryByText(group('sales'))).not.toBeInTheDocument()
  })

  it('shows no button when nothing is left to create', async () => {
    renderMenu(['sales', 'aftersales'], [])
    await waitFor(() => expect(screen.getByTestId('where')).toBeInTheDocument())
    expect(screen.queryByRole('button', { name: i18n.t('shell.newMenu.button') })).not.toBeInTheDocument()
  })

  it('is driven by the keyboard: arrows move, Enter picks, Escape closes', async () => {
    const user = userEvent.setup()
    renderMenu(['sales', 'aftersales'])
    const target = await button()
    target.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.getByRole('menu')).toBeInTheDocument())
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument())

    target.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.getByRole('menu')).toBeInTheDocument())
    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/valuations +create'))
  })
})
