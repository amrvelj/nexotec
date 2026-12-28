// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { mirrorKey, SignedIn, TEST_USER_ID } from '../test/SignedIn'
import { installFakeBackend } from '../test/fakeBackend'
import { resetAllGridLayouts, useGridPreferences } from '../shared/grid/useGridPreferences'
import { DmsShell } from './DmsShell'

// KAN-946 — UI/UX Specification, «Global reset»: User menu → «Alle Grid-Layouts
// zurücksetzen» deletes every `grid:*` scope of the user (`DELETE
// /v1/me/grid-layouts`), after a confirmation dialog. Every open grid shows its
// module default at once, without a reload; saved views stay.

const JSDOM_WIDTH = window.innerWidth

afterEach(async () => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: JSDOM_WIDTH })
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

const UI_PREFS = {
  method: 'GET' as const,
  match: /\/me\/preferences\/ui$/,
  handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'de', density: 'default' } }),
}

async function openResetDialog() {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  renderWithProviders(
    <DmsShell>
      <p>content</p>
    </DmsShell>,
  )
  const nav = await screen.findByRole('navigation', { name: i18n.t('shell.sidebar.mainNavigation') })
  await userEvent.click(within(nav).getByRole('button', { name: i18n.t('shell.sidebar.accountMenu') }))
  await userEvent.click(await screen.findByRole('menuitem', { name: i18n.t('shell.resetGridLayouts.menu') }))
  return screen.findByRole('dialog', { name: i18n.t('shell.resetGridLayouts.title') })
}

describe('DmsShell — «Alle Grid-Layouts zurücksetzen» (KAN-946)', () => {
  it('the account menu offers it, and it asks before anything is deleted', async () => {
    const backend = installFakeBackend([UI_PREFS, { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 204, body: null }) }])
    const dialog = await openResetDialog()

    expect(within(dialog).getByText(i18n.t('shell.resetGridLayouts.body'))).toBeInTheDocument()
    expect(backend.callsTo(/\/me\/grid-layouts$/, 'DELETE')).toHaveLength(0)

    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: i18n.t('shell.resetGridLayouts.title') })).not.toBeInTheDocument())
    expect(backend.callsTo(/\/me\/grid-layouts$/, 'DELETE')).toHaveLength(0)
  })

  it('confirming deletes every grid layout once and closes the dialog', async () => {
    const backend = installFakeBackend([UI_PREFS, { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 204, body: null }) }])
    const dialog = await openResetDialog()

    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('shell.resetGridLayouts.confirm') }))

    await waitFor(() => expect(backend.callsTo(/\/me\/grid-layouts$/, 'DELETE')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: i18n.t('shell.resetGridLayouts.title') })).not.toBeInTheDocument())
  })

  it('a failed reset says so in the dialog and keeps it open', async () => {
    installFakeBackend([UI_PREFS, { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 500, body: { error: { code: 'internal', message: 'x' } } }) }])
    const dialog = await openResetDialog()

    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('shell.resetGridLayouts.confirm') }))

    expect(await within(dialog).findByText(i18n.t('shell.resetGridLayouts.failed'))).toBeInTheDocument()
  })

  it('a reset nobody answered is not said to have failed (KAN-1719)', async () => {
    const drop = () => {
      throw new TypeError('Failed to fetch')
    }
    installFakeBackend([UI_PREFS, { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: drop }])
    const dialog = await openResetDialog()

    await userEvent.click(within(dialog).getByRole('button', { name: i18n.t('shell.resetGridLayouts.confirm') }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(i18n.t('common.noAnswer.write'))
  })
})

function Grid({ gridKey }: { gridKey: string }) {
  const { sort, setSort } = useGridPreferences(gridKey, { sort: [{ field: 'name', direction: 'asc' }] })
  return (
    <div>
      <p data-testid={`sort-${gridKey}`}>{JSON.stringify(sort)}</p>
      <button type="button" onClick={() => setSort([{ field: 'createdAt', direction: 'desc' }])}>
        sort {gridKey}
      </button>
    </div>
  )
}

async function openGrid(gridKey: string) {
  render(<Grid gridKey={gridKey} />, { wrapper: SignedIn })
  await screen.findByTestId(`sort-${gridKey}`)
}

describe('resetAllGridLayouts — an open grid shows its default at once (KAN-946)', () => {
  it('a stored layout goes back to the module default, and the local copy goes with it', async () => {
    window.localStorage.setItem(mirrorKey('dms.preferences.grid.contacts'), JSON.stringify({ schemaVersion: 1, columnLayout: null, sort: [{ field: 'city', direction: 'desc' }] }))
    window.localStorage.setItem(mirrorKey('dms.preferences.views.contacts'), JSON.stringify({ schemaVersion: 1, views: [] }))
    // KAN-1655: a colleague's copy at the same browser is no part of it.
    window.localStorage.setItem(mirrorKey('dms.preferences.grid.contacts', 'user-2'), '{}')
    installFakeBackend([
      { method: 'GET', match: /\/me\/preferences\/grid:contacts$/, handler: () => ({ payload: {} }) },
      { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 204, body: null }) },
    ])
    await openGrid('contacts')
    expect(screen.getByTestId('sort-contacts')).toHaveTextContent('city')

    await act(() => resetAllGridLayouts(TEST_USER_ID))

    expect(screen.getByTestId('sort-contacts')).toHaveTextContent('"name"')
    expect(window.localStorage.getItem(mirrorKey('dms.preferences.grid.contacts'))).toBeNull()
    expect(window.localStorage.getItem(mirrorKey('dms.preferences.grid.contacts', 'user-2'))).not.toBeNull()
    // saved views are no layout
    expect(window.localStorage.getItem(mirrorKey('dms.preferences.views.contacts'))).not.toBeNull()
  })

  it('a change still waiting on its debounce is dropped, never stored after the delete', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/me\/preferences\/grid:stock$/, handler: () => ({ payload: {} }) },
      { method: 'PUT', match: /\/me\/preferences\/grid:stock$/, handler: () => ({ scope: 'grid:stock', payload: {}, updatedAt: null }) },
      { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 204, body: null }) },
    ])
    await openGrid('stock')
    await userEvent.click(screen.getByRole('button', { name: 'sort stock' }))

    await act(() => resetAllGridLayouts(TEST_USER_ID))
    await new Promise((resolve) => setTimeout(resolve, 700)) // past the 500 ms debounce

    expect(backend.callsTo(/\/me\/preferences\/grid:stock$/, 'PUT')).toHaveLength(0)
    expect(screen.getByTestId('sort-stock')).toHaveTextContent('"name"')
  })

  it('a failed reset changes nothing: the dropped change is sent after all', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /\/me\/preferences\/grid:offers$/, handler: () => ({ payload: {} }) },
      { method: 'PUT', match: /\/me\/preferences\/grid:offers$/, handler: () => ({ scope: 'grid:offers', payload: {}, updatedAt: null }) },
      { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 500, body: { error: { code: 'internal', message: 'x' } } }) },
    ])
    await openGrid('offers')
    await userEvent.click(screen.getByRole('button', { name: 'sort offers' }))

    await act(async () => {
      await expect(resetAllGridLayouts(TEST_USER_ID)).rejects.toBeTruthy()
    })

    await waitFor(() => expect(backend.callsTo(/\/me\/preferences\/grid:offers$/, 'PUT')).toHaveLength(1))
    expect(screen.getByTestId('sort-offers')).toHaveTextContent('createdAt')
  })

  it('a first read still on its way when the reset lands does not bring the old layout back', async () => {
    let answerRead: (value: unknown) => void = () => {}
    installFakeBackend([
      { method: 'GET', match: /\/me\/preferences\/grid:deals$/, handler: () => new Promise((resolve) => { answerRead = resolve }) },
      { method: 'DELETE', match: /\/me\/grid-layouts$/, handler: () => ({ __status: 204, body: null }) },
    ])
    await openGrid('deals')

    await act(() => resetAllGridLayouts(TEST_USER_ID))
    await act(async () => {
      answerRead({ payload: { schemaVersion: 1, columnLayout: null, sort: [{ field: 'city', direction: 'desc' }] } })
      await new Promise((resolve) => setTimeout(resolve, 50))
    })

    expect(screen.getByTestId('sort-deals')).toHaveTextContent('"name"')
    expect(window.localStorage.getItem(mirrorKey('dms.preferences.grid.deals'))).toBeNull()
  })
})
