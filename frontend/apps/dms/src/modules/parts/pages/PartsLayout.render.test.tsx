// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen } from '@testing-library/react'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { PartsLayout } from './PartsLayout'
import { PartsIndexRedirect } from './PartsIndexRedirect'

// KAN-963 (decision 185): «Teile» is a tab bar whose tabs are pages; `/parts` opens the first.
describe('«Teile» (KAN-963)', () => {
  it('opens the articles tab, marked as the page shown', async () => {
    installFakeBackend([])
    renderWithProviders(
      <Routes>
        <Route path="/parts" element={<PartsLayout />}>
          <Route index element={<PartsIndexRedirect />} />
          <Route path="articles" element={<p>the articles</p>} />
        </Route>
      </Routes>,
      { route: '/parts' },
    )
    expect(await screen.findByText('the articles')).toBeTruthy()
    const tab = screen.getByRole('link', { name: i18n.t('parts.tabs.articles') })
    expect(tab.getAttribute('aria-current')).toBe('page')
  })

  it('«Lieferanten» comes after «Teile ohne Auftrag» (section 3.17), marked when a supplier\'s list is shown', async () => {
    installFakeBackend([])
    renderWithProviders(
      <Routes>
        <Route path="/parts" element={<PartsLayout />}>
          <Route path="suppliers" element={<p>the suppliers</p>} />
        </Route>
      </Routes>,
      { route: '/parts/suppliers' },
    )
    expect(await screen.findByText('the suppliers')).toBeTruthy()
    expect(screen.getAllByRole('link').map((link) => link.textContent)).toEqual([
      i18n.t('parts.tabs.articles'),
      i18n.t('parts.tabs.withoutOrder'),
      i18n.t('parts.tabs.suppliers'),
    ])
    expect(screen.getByRole('link', { name: i18n.t('parts.tabs.suppliers') }).getAttribute('aria-current')).toBe('page')
  })
})
