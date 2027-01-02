// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import i18n from '../i18n'
import { installFakeBackend } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { DmsShell } from './DmsShell'

// KAN-1876: «Kommen» / «Gehen» at the top of every desktop screen, left of «+ Neu».

const MY_STAMP = /\/worktime\/my-stamp$/
const nav = () => screen.findByRole('navigation', { name: i18n.t('shell.sidebar.mainNavigation') })
const shell = () =>
  renderWithProviders(
    <DmsShell>
      <div />
    </DmsShell>,
  )

describe('DmsShell — the stamp in the top bar (KAN-1876)', () => {
  it('stands left of «+ Neu» for who stamps', async () => {
    installFakeBackend([
      { method: 'GET', match: MY_STAMP, handler: () => ({ stamps: true, open: null, missing: [], noticeDue: false, hoursToday: [] }) },
    ])
    shell()
    const stamp = await screen.findByRole('button', { name: 'Kommen' })
    const slot = stamp.closest('[data-topbar-actions]')!
    expect([...slot.querySelectorAll('button')].map((button) => button.textContent)).toEqual(['Kommen', i18n.t('shell.newMenu.button')])
  })

  it('leaves the bar as it was for everybody else', async () => {
    const backend = installFakeBackend([])
    shell()
    await nav()
    await waitFor(() => expect(backend.callsTo(MY_STAMP)).toHaveLength(1))
    expect(document.querySelector('[data-stamp]')).toBeNull()
  })
})
