// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import type { ContactRead } from '../../../../api/types'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ContactDetailPage } from '../../pages/ContactDetailPage'
import { ContactCreateFlow } from '../ContactCreateFlow'
import { HistoryTab } from './HistoryTab'

// KAN-1683 — «Keine Werbung» on the contact's page: set, removed and set
// again, with the day and who set it, in the four languages. The expected
// words are written out, never read back through i18n.t().

const RITA = '0192f0a0-0000-7000-8000-00000000a001'

const WORDS = {
  de: { mark: 'Keine Werbung', set: 'Gesetzt am 04.03.2026 von Rita Berger', unknown: 'Gesetzt am 04.03.2026 von Unbekannter Benutzer' },
  fr: { mark: 'Pas de publicité', set: 'Défini le 04.03.2026 par Rita Berger', unknown: 'Défini le 04.03.2026 par Utilisateur inconnu' },
  it: { mark: 'Nessuna pubblicità', set: 'Impostato il 04.03.2026 da Rita Berger', unknown: 'Impostato il 04.03.2026 da Utente sconosciuto' },
  en: { mark: 'No advertising', set: 'Set on 04.03.2026 by Rita Berger', unknown: 'Set on 04.03.2026 by Unknown user' },
} as const

const MARKED: Partial<ContactRead> = {
  noAdvertising: true,
  noAdvertisingAt: '2026-03-04T09:30:00Z',
  noAdvertisingById: RITA,
  noAdvertisingByLabel: 'Rita Berger',
}
const UNMARKED: Partial<ContactRead> = {
  noAdvertising: false,
  noAdvertisingAt: null,
  noAdvertisingById: null,
  noAdvertisingByLabel: null,
}

/** The contact's page on a server that keeps the mark, its day and who set it. */
function openPage(start: Partial<ContactRead> = UNMARKED, refuse?: () => unknown) {
  let current = contact({ id: 'c1', ...start })
  const empty = () => ({ items: [], nextCursor: null })
  const backend = installFakeBackend([
    ...['phones', 'emails', 'vehicles', 'external-ids', 'audit-log'].map((part) => ({
      match: new RegExp(`^/contacts/c1/${part}$`),
      handler: empty,
    })),
    { match: /^\/sales\/(offers|contracts)$/, handler: empty },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    {
      method: 'PATCH',
      match: /^\/contacts\/c1$/,
      handler: (req: { body: unknown }) => {
        if (refuse) return refuse()
        const wanted = (req.body as { noAdvertising: boolean }).noAdvertising
        current = { ...current, ...(wanted ? MARKED : UNMARKED), version: current.version + 1 }
        return current
      },
    },
    { match: /^\/contacts\/c1$/, handler: () => current },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
    </Routes>,
    { route: '/contacts/c1' },
  )
  return backend
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('«Keine Werbung» on the contact page (KAN-1683)', () => {
  it.each(Object.entries(WORDS))('is set, removed and set again in %s, saying the day and who', async (language, words) => {
    await i18n.changeLanguage(language)
    const backend = openPage()
    const user = userEvent.setup()
    const box = await screen.findByRole('checkbox', { name: words.mark })
    expect(box).not.toBeChecked()

    await user.click(box)
    expect(await screen.findByText(words.set)).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: words.mark })).toBeChecked()

    await user.click(screen.getByRole('checkbox', { name: words.mark }))
    await waitFor(() => expect(screen.queryByText(words.set)).toBeNull())
    expect(screen.getByRole('checkbox', { name: words.mark })).not.toBeChecked()

    await user.click(screen.getByRole('checkbox', { name: words.mark }))
    expect(await screen.findByText(words.set)).toBeInTheDocument()

    // Only the mark travels: the day and the person are the server's.
    const sent = backend.callsTo(/^\/contacts\/c1$/, 'PATCH')
    expect(sent.map((call) => call.body)).toEqual([{ noAdvertising: true }, { noAdvertising: false }, { noAdvertising: true }])
  })

  it.each(Object.entries(WORDS))('a colleague nobody here may name reads as unknown in %s', async (language, words) => {
    await i18n.changeLanguage(language)
    openPage({ ...MARKED, noAdvertisingByLabel: null })
    expect(await screen.findByText(words.unknown)).toBeInTheDocument()
  })

  it('says when the objection was not saved, and the box stays as it is stored', async () => {
    openPage(UNMARKED, () => status(403, { error: { code: 'forbidden', message: 'no' } }))
    const user = userEvent.setup()
    await user.click(await screen.findByRole('checkbox', { name: 'Keine Werbung' }))
    expect((await screen.findByRole('alert')).textContent).not.toBe('')
    expect(screen.getByRole('checkbox', { name: 'Keine Werbung' })).not.toBeChecked()
  })
})

describe('«Keine Werbung» on the create form (KAN-1683)', () => {
  it('sends the mark alone when it is ticked', async () => {
    const backend = installFakeBackend([
      { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
      { method: 'POST', match: /^\/contacts$/, handler: (req: { body: unknown }) => contact({ id: 'new-1', ...(req.body as object) }) },
    ])
    const user = userEvent.setup()
    const { container } = renderWithProviders(<ContactCreateFlow initialContactType="business" onSuccess={() => {}} onCancel={() => {}} />)
    const field = (name: string) => container.querySelector<HTMLInputElement>(`input[data-path="${name}"]`)!
    await waitFor(() => expect(field('companyName')).not.toBeNull())
    await user.click(field('companyName'))
    await user.paste('Muster AG')
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') }))
    await user.click(screen.getByLabelText('Keine Werbung'))
    await user.click(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
    await user.click(screen.getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }))
    await user.paste('info@muster.ch')
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.actions.submit') }))
    await waitFor(() => expect(backend.callsTo(/^\/contacts$/, 'POST')).toHaveLength(1))
    const sent = backend.callsTo(/^\/contacts$/, 'POST')[0].body as Record<string, unknown>
    expect(sent.noAdvertising).toBe(true)
    expect(Object.keys(sent).filter((key) => key.startsWith('noAdvertising'))).toEqual(['noAdvertising'])
  })
})

describe('the History tab reads the mark (KAN-1683)', () => {
  it('names the day and the person of a removed mark, and a merge that carried it', async () => {
    installFakeBackend([])
    const base = { entityType: 'contact', entityId: 'c1', tenantId: 'group-1', actorId: null, reason: null }
    renderWithProviders(
      <HistoryTab
        events={[
          {
            ...base,
            id: 'ev-1',
            action: 'update',
            before: { no_advertising: true, no_advertising_at: '2026-03-04T09:30:00Z', no_advertising_by_id: RITA },
            after: { no_advertising: false, no_advertising_at: null, no_advertising_by_id: null },
            createdAt: '2026-10-01T10:00:00Z',
          },
          { ...base, id: 'ev-2', action: 'merge', before: null, after: { noAdvertisingCarried: true }, createdAt: '2026-10-02T10:00:00Z' },
        ]}
        loading={false}
        error={null}
        locale="de-CH"
        idLabels={{ [RITA]: 'Rita Berger' }}
        countryLabels={{}}
      />,
    )
    const text = document.body.textContent ?? ''
    expect(text).toContain('Keine Werbung')
    expect(text).toContain('Keine Werbung seit')
    expect(text).toMatch(/04\.03\.2026 \d{2}:\d{2}/)
    expect(text).toContain('Gesetzt von')
    expect(text).toContain('Rita Berger')
    expect(text).toContain('«Keine Werbung» übernommen')
    expect(text).not.toContain(RITA)
    expect(text).not.toContain('no_advertising')
  })
})
