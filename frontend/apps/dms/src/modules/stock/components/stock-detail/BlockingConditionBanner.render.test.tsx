// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { BlockingConditionBanner } from './BlockingConditionBanner'

// KAN-934 — the way out of «Marke»/«Typ» is the row menu's own action:
// offered once for both fields, its reason shown when the car's state
// disables it, nothing when the role may not take it.
const CONDITIONS = [
  { field: 'Marke', message: 'Keine Marke hinterlegt.' },
  { field: 'Typ', message: 'Kein Modell hinterlegt.' },
  { field: 'Bilder', message: 'Keine eigenen Fotografien vorhanden.' },
]

describe('BlockingConditionBanner — the way out (KAN-934)', () => {
  beforeEach(() => {
    installFakeBackend([])
  })

  it('offers one action for both identity fields and runs it', async () => {
    const user = userEvent.setup()
    const onClick = vi.fn()
    const action = { label: i18n.t('stockDetail.configuration.edit'), icon: null, onClick }
    renderWithProviders(<BlockingConditionBanner conditions={CONDITIONS} fieldActions={{ Marke: action, Typ: action }} />)

    const buttons = screen.getAllByRole('button', { name: i18n.t('stockDetail.configuration.edit') })
    expect(buttons).toHaveLength(1)
    await user.click(buttons[0])
    expect(onClick).toHaveBeenCalledTimes(1)
  })

  it('a disabled way out shows its reason instead of a button', () => {
    const reason = i18n.t('stockDetail.configuration.reservedByContract')
    const action = { label: i18n.t('stockDetail.configuration.edit'), icon: null, onClick: vi.fn(), disabled: true, disabledReason: reason }
    renderWithProviders(<BlockingConditionBanner conditions={CONDITIONS} fieldActions={{ Marke: action, Typ: action }} />)

    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.getByText(reason, { exact: false })).toBeInTheDocument()
  })

  it('without an action (the role may take none) the conditions are named alone', () => {
    renderWithProviders(<BlockingConditionBanner conditions={CONDITIONS} />)

    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(3)
  })
})

// KAN-949 (E2E 2026-12-03): the title read «4 Punkt(e) verhindern die Publikation» — a plural
// key in every language, never «(e)».
describe('BlockingConditionBanner — the title counts in words (KAN-949)', () => {
  beforeEach(() => {
    installFakeBackend([])
  })

  it('says one point in the singular and several in the plural', () => {
    const { unmount } = renderWithProviders(<BlockingConditionBanner conditions={CONDITIONS.slice(0, 1)} />)
    expect(screen.getByText('1 Punkt verhindert die Publikation')).toBeInTheDocument()
    unmount()

    renderWithProviders(<BlockingConditionBanner conditions={CONDITIONS} />)
    expect(screen.getByText('3 Punkte verhindern die Publikation')).toBeInTheDocument()
    expect(screen.queryByText(/\(e\)/)).toBeNull()
  })

  it('has no «(s)», «(e)» or «/i» form in any language', async () => {
    for (const lng of ['de', 'en', 'fr', 'it']) {
      await i18n.loadLanguages(lng)
      const fixed = i18n.getFixedT(lng)
      for (const count of [1, 4]) {
        expect(fixed('stockDetail.publishing.blockingBannerTitle', { count })).not.toMatch(/\((e|s)\)|\/i\b/)
      }
    }
  })
})
