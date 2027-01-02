// @vitest-environment jsdom
import { startTransition, useLayoutEffect, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { act, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { installFakeBackend } from '../test/fakeBackend'
import { mirrorKey, SignedIn, TEST_USER_ID } from '../test/SignedIn'
import { resetPersistedScopes, usePersistedPreference } from './usePersistedPreference'

// KAN-1925 — «Alle Grid-Layouts zurücksetzen» reaches every list that is on screen, one that has only just opened
// too, and nothing a closing list still had to store survives it. The nightly run of 31.12.2026 caught the first
// gap: a list enters the register of mounted lists after it is painted, and a reset in between cleared the
// stored layout and left the list as it stood.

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

function backendWithAStoredLayout(stored: () => void = () => undefined) {
  localStorage.setItem(mirrorKey(STORED), JSON.stringify({ schemaVersion: 1, density: 'compact' }))
  return installFakeBackend([
    { method: 'GET', match: /\/me\/preferences\/grid:(new|other)$/, handler: () => ({ payload: {} }) },
    { method: 'PUT', match: /\/me\/preferences\/grid:new$/, handler: () => {
      stored()
      return { scope: 'grid:new', payload: {}, updatedAt: null }
    } },
  ])
}

/** Starts a reset in the very commit it is drawn in. */
function ResetAsItAppears({ start }: { start: () => void }) {
  useLayoutEffect(start, [start])
  return null
}

const reactActs = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
let root: Root | undefined
/** Draws as a browser does: `act` would run the effects still waiting before the reset goes on. */
function draw(page: ReactNode, container: HTMLElement = document.body.appendChild(document.createElement('div'))) {
  reactActs.IS_REACT_ACT_ENVIRONMENT = false
  root ??= createRoot(container)
  root.render(<SignedIn>{page}</SignedIn>)
  return container
}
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
  const start = () => {
    drawn.push(document.body.textContent)
    reset = resetWith(async () => undefined)
  }
  const container = draw(<><List /><ResetAsItAppears start={start} /></>)
  await expect.poll(() => reset !== undefined).toBe(true)
  await reset
  await expect.poll(() => container.textContent).toBe('normal')
  expect(drawn).toEqual(['compact']) // it stood there with the stored layout when the reset began
})

it('reaches a list whose drawing began before the reset and ended after it', async () => {
  backendWithAStoredLayout()
  const order: string[] = []
  let show: () => void = () => undefined
  let begun = false
  // A page change is drawn in slices: React hands over between two components once its slice is used up.
  function ResetWhileDrawing() {
    if (!begun) {
      begun = true
      void resetWith(async () => undefined).then(() => order.push('reset done'))
    }
    return null
  }
  function UsesUpTheSlice() {
    const until = performance.now() + 30
    while (performance.now() < until);
    return null
  }
  function Page() {
    const [shown, setShown] = useState(false)
    show = () => startTransition(() => setShown(true))
    useLayoutEffect(() => {
      if (shown) order.push('on screen')
    }, [shown])
    return shown ? <><List /><ResetWhileDrawing /><UsesUpTheSlice /><UsesUpTheSlice /></> : <p>leer</p>
  }
  const container = draw(<Page />)
  await expect.poll(() => container.textContent).toBe('leer')
  show()
  await expect.poll(() => order).toEqual(['reset done', 'on screen'])
  await expect.poll(() => container.textContent).toBe('normal')
})

it('puts a list back once: one that shows another list afterwards keeps that one\'s layout', async () => {
  backendWithAStoredLayout()
  function AnyList({ name }: { name: string }) {
    return <p>{usePersistedPreference<Prefs>(`grid:${name}`, `dms.preferences.grid.${name}`, DEFAULTS).value.density}</p>
  }
  const { rerender } = render(<AnyList name="new" />, { wrapper: SignedIn })
  await screen.findByText('compact')
  await act(() => resetWith(async () => undefined))
  expect(screen.getByText('normal')).toBeInTheDocument()

  localStorage.setItem(mirrorKey('dms.preferences.grid.other'), JSON.stringify({ schemaVersion: 1, density: 'wide' }))
  rerender(<AnyList name="other" />)

  expect(screen.getByText('wide')).toBeInTheDocument()
})

it('leaves nothing behind that a list still had to store when it closes in the moment the reset begins', async () => {
  const order: string[] = []
  const backend = backendWithAStoredLayout(() => order.push('stored'))
  const container = draw(<List />)
  await expect.poll(() => container.textContent).toBe('compact')
  await expect.poll(() => backend.callsTo(/\/me\/preferences\/grid:new$/, 'GET').length).toBe(1)
  container.querySelector('button')?.click()
  await expect.poll(() => container.textContent).toBe('wide')
  let reset: Promise<void> | undefined
  const start = () => {
    reset = resetWith(async () => order.push('deleted'))
  }
  draw(<ResetAsItAppears start={start} />)
  await expect.poll(() => reset !== undefined).toBe(true)
  await reset
  await new Promise((resolve) => setTimeout(resolve, 600)) // past the 500 ms debounce
  expect(order.at(-1)).toBe('deleted') // stored before it or not at all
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
