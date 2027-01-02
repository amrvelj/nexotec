// @vitest-environment jsdom
import { useLayoutEffect, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { act, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { installFakeBackend } from '../test/fakeBackend'
import { mirrorKey, SignedIn, TEST_USER_ID } from '../test/SignedIn'
import { resetPersistedScopes, usePersistedPreference } from './usePersistedPreference'

// KAN-1925 — «Alle Grid-Layouts zurücksetzen» reaches every list that is on screen, one that has only just opened
// too. The nightly run of 31.12.2026 caught the gap: a list entered the register of mounted lists after it was
// painted, so a reset in between cleared the stored layout and left the list as it stood.

interface Prefs {
  schemaVersion: number
  density: string
}
const DEFAULTS: Prefs = { schemaVersion: 1, density: 'normal' }
const STORED = 'dms.preferences.grid.new'

function List() {
  const { value, update } = usePersistedPreference<Prefs>('grid:new', STORED, DEFAULTS)
  return <button onClick={() => update({ density: 'wide' })}>{value.density}</button>
}

const resetWith = (remove: () => Promise<unknown>) => resetPersistedScopes('grid:', 'dms.preferences.grid.', TEST_USER_ID, remove)

function backendWithAStoredLayout() {
  localStorage.setItem(mirrorKey(STORED), JSON.stringify({ schemaVersion: 1, density: 'compact' }))
  return installFakeBackend([
    { method: 'GET', match: /\/me\/preferences\/grid:new$/, handler: () => ({ payload: {} }) },
    { method: 'PUT', match: /\/me\/preferences\/grid:new$/, handler: () => ({ scope: 'grid:new', payload: {}, updatedAt: null }) },
  ])
}

const reactActs = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
let root: Root | undefined
afterEach(() => {
  root?.unmount()
  root = undefined
  document.body.replaceChildren()
  reactActs.IS_REACT_ACT_ENVIRONMENT = true
  localStorage.clear()
})

it('reaches a list in the very moment it appears', async () => {
  backendWithAStoredLayout()
  let reset: Promise<void> | undefined
  const drawn: (string | null)[] = []
  const container = document.body.appendChild(document.createElement('div'))
  function ResetAsItAppears() {
    useLayoutEffect(() => {
      drawn.push(container.textContent)
      reset = resetWith(async () => undefined)
    }, [])
    return null
  }
  // Drawn as a browser draws it: `act` would run the effects still waiting before the reset goes on.
  reactActs.IS_REACT_ACT_ENVIRONMENT = false
  root = createRoot(container)
  root.render(<SignedIn><List /><ResetAsItAppears /></SignedIn>)
  await expect.poll(() => reset !== undefined).toBe(true)
  await reset
  await expect.poll(() => container.textContent).toBe('normal')
  expect(drawn).toEqual(['compact']) // it stood there with the stored layout when the reset began
})

it('reaches a list that opens while the server is still deleting, and drops what was changed meanwhile', async () => {
  const backend = backendWithAStoredLayout()
  let open: () => void = () => undefined
  function Page() {
    const [shown, setShown] = useState(false)
    open = () => setShown(true)
    return shown ? <List /> : <p>leer</p>
  }
  render(<Page />, { wrapper: SignedIn })
  await screen.findByText('leer')
  let deleted: () => void = () => undefined
  const reset = resetWith(() => new Promise<void>((resolve) => (deleted = resolve)))
  act(() => open())
  const list = screen.getByRole('button', { name: 'compact' })
  act(() => list.click())
  expect(list).toHaveTextContent('wide')

  await act(async () => {
    deleted()
    await reset
  })

  expect(list).toHaveTextContent('normal')
  await act(() => new Promise((resolve) => setTimeout(resolve, 600))) // past the 500 ms debounce
  expect(backend.callsTo(/\/me\/preferences\/grid:new$/, 'PUT')).toHaveLength(0)
})
