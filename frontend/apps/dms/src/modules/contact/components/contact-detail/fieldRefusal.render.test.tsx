// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ContactRead } from '../../../../api/types'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { contact } from '../../../../test/fixtures'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ContactDetailPage } from '../../pages/ContactDetailPage'

// KAN-1699 — every field of the contact page that saves at once says a
// refused save beside itself (the box stays as stored, a typed value stays
// typed), and a stale version offers «Neu laden», which reads the contact
// again. The words are written out, never read back through i18n.t().

const STALE = () => status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 7 } } })
const FORBIDDEN = () => status(403, { error: { code: 'forbidden', message: 'no' } })

function openPage(start: Partial<ContactRead> = {}, refuse: () => unknown = STALE) {
  const current = contact({ id: 'c1', roles: ['supplier'], tags: ['VIP'], contactGroups: [], ...start })
  const empty = () => ({ items: [], nextCursor: null })
  const backend = installFakeBackend([
    ...['phones', 'emails', 'vehicles', 'external-ids', 'audit-log'].map((part) => ({
      match: new RegExp(`^/contacts/c1/${part}$`),
      handler: empty,
    })),
    { match: /^\/sales\/(offers|contracts)$/, handler: empty },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    {
      match: /^\/dealerships\/[^/]+\/contact-groups$/,
      handler: () => ({
        items: [
          { valueCode: 'flotte', labelDe: 'Flotte', labelFr: 'Flotte', labelIt: 'Flotta', labelEn: 'Fleet', active: true, enabled: true, sortOrder: 1 },
        ],
      }),
    },
    { method: 'PATCH', match: /^\/contacts\/c1$/, handler: refuse },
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

/** The picks a multi-select shows as pills, read inside the field named `label` — never the
 * dropdown's options. */
function pills(label: string): string[] {
  const input = screen.getByRole('textbox', { name: label })
  const field = input.closest('.mantine-MultiSelect-root, .mantine-InputWrapper-root')
  if (!field) throw new Error(`no field wrapper for ${label}`)
  return [...field.querySelectorAll('.mantine-Pill-label')].map((pill) => pill.textContent ?? '')
}

const BOXES = [
  { label: 'Nicht kontaktieren', start: {}, sent: { lifecycleStatus: 'do_not_contact' } },
  { label: 'Marketing-Einwilligung', start: { marketingConsent: false }, sent: { marketingConsent: true } },
  { label: 'MWST-pflichtig', start: { vatRegistered: false }, sent: { vatRegistered: true } },
  { label: 'MWST-Status bestätigt', start: { vatStatusConfirmed: false }, sent: { vatStatusConfirmed: true } },
  { label: 'Newsletter', start: { newsletter: false }, sent: { newsletter: true } },
] as const

describe('a refused box on the contact page (KAN-1699)', () => {
  it.each(BOXES)('«$label» says the refusal, stays as stored and offers «Neu laden»', async ({ label, start, sent }) => {
    const backend = openPage(start)
    const user = userEvent.setup()
    const box = await screen.findByRole('checkbox', { name: label })
    expect(box).not.toBeChecked()
    await user.click(box)
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).not.toBe('')
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH').map((call) => call.body)).toEqual([sent])
    expect(screen.getByRole('checkbox', { name: label })).not.toBeChecked()
    const before = backend.callsTo(/^\/contacts\/c1$/, 'GET').length
    await user.click(within(alert).getByRole('button', { name: 'Neu laden' }))
    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1$/, 'GET').length).toBeGreaterThan(before))
  })

  it('a refusal that is no stale version offers no «Neu laden»', async () => {
    openPage({ newsletter: false }, FORBIDDEN)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('checkbox', { name: 'Newsletter' }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).not.toBe('')
    expect(within(alert).queryByRole('button')).toBeNull()
  })
})

describe('a refused text on the contact page keeps what was typed (KAN-1699)', () => {
  it.each([
    { label: 'Website', key: 'website', typed: 'www.muster.ch' },
    { label: 'Notizen', key: 'notes', typed: 'Ruft nur abends an' },
  ])('$label stays open with the typed value and says the refusal', async ({ label, key, typed }) => {
    const backend = openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: `${label} bearbeiten` }))
    const field = screen.getByRole('textbox', { name: label })
    await user.type(field, typed)
    await user.tab()
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).not.toBe('')
    expect(within(alert).getByRole('button', { name: 'Neu laden' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: label })).toHaveValue(typed)
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH').map((call) => call.body)).toEqual([{ [key]: typed }])
  })

  it('Tags keeps the typed tag beside the refusal', async () => {
    const backend = openPage()
    const user = userEvent.setup()
    const field = await screen.findByRole('textbox', { name: 'Tags' })
    await user.type(field, 'Stammkunde{Enter}')
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).not.toBe('')
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH').map((call) => call.body)).toEqual([{ tags: ['VIP', 'Stammkunde'] }])
    expect(screen.getByText('Stammkunde')).toBeInTheDocument()
  })
})

describe('a refused pick on the contact page (KAN-1699)', () => {
  it('Kontaktgruppen says the refusal', async () => {
    const backend = openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('textbox', { name: 'Kontaktgruppen' }))
    await user.click(await screen.findByRole('option', { name: 'Flotte' }))
    expect((await screen.findByRole('alert')).textContent).not.toBe('')
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH').map((call) => call.body)).toEqual([{ contactGroups: ['flotte'] }])
  })

  it('Rollen says the refusal', async () => {
    const backend = openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('textbox', { name: 'Rollen' }))
    await user.click(await screen.findByRole('option', { name: 'Kunde' }))
    expect((await screen.findByRole('alert')).textContent).not.toBe('')
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH').map((call) => call.body)).toEqual([{ roles: ['supplier', 'customer'] }])
  })
})

describe('the page menu’s «Nicht kontaktieren» (KAN-1699)', () => {
  it('says a refused toggle above the tabs and offers «Neu laden», which reads the contact again', async () => {
    const backend = openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Weitere Aktionen' }))
    await user.click(await screen.findByRole('menuitem', { name: /Nicht kontaktieren/ }))
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Neu laden')
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH').map((call) => call.body)).toEqual([{ lifecycleStatus: 'do_not_contact' }])
    const before = backend.callsTo(/^\/contacts\/c1$/, 'GET').length
    await user.click(within(alert).getByRole('button', { name: 'Neu laden' }))
    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1$/, 'GET').length).toBeGreaterThan(before))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  })
})

describe('the contact page drops no save result (KAN-1699)', () => {
  it('no field calls the save as `void onSaveField(` or `void saveField(`', () => {
    const files = import.meta.glob('../../**/*.tsx', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
    const offenders = Object.entries(files)
      .filter(([path]) => !path.includes('.test.'))
      .filter(([, source]) => /void (onSaveField|saveField)\(/.test(source))
      .map(([path]) => path)
    expect(Object.keys(files).length).toBeGreaterThan(10)
    expect(offenders).toEqual([])
  })
})

describe('«Neu laden» after a refused save reads the contact again (KAN-1699, review)', () => {
  it.each([
    { label: 'Website', typed: 'www.muster.ch' },
    { label: 'Notizen', typed: 'Ruft nur abends an' },
  ])('$label: pressed while the editor has the focus, it sends nothing again and reloads', async ({ label, typed }) => {
    const backend = openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: `${label} bearbeiten` }))
    await user.type(screen.getByRole('textbox', { name: label }), typed)
    await user.tab()
    const alert = await screen.findByRole('alert')
    await user.click(screen.getByRole('textbox', { name: label }))
    const before = backend.callsTo(/^\/contacts\/c1$/, 'GET').length

    await user.click(within(alert).getByRole('button', { name: 'Neu laden' }))

    await waitFor(() => expect(backend.callsTo(/^\/contacts\/c1$/, 'GET').length).toBeGreaterThan(before))
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')).toHaveLength(1)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByRole('textbox', { name: label })).toBeNull()
  })

  it('Tags: the refused tag goes with the refusal, the stored tags show again', async () => {
    openPage()
    const user = userEvent.setup()
    await user.type(await screen.findByRole('textbox', { name: 'Tags' }), 'Stammkunde{Enter}')
    const alert = await screen.findByRole('alert')
    expect(screen.getByText('Stammkunde')).toBeInTheDocument()
    await user.click(within(alert).getByRole('button', { name: 'Neu laden' }))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    expect(screen.queryByText('Stammkunde')).toBeNull()
    expect(screen.getByText('VIP')).toBeInTheDocument()
  })

  it('Rollen keeps the refused pick beside the refusal, as Kontaktgruppen and Tags do', async () => {
    openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('textbox', { name: 'Rollen' }))
    await user.click(await screen.findByRole('option', { name: 'Kunde' }))
    await screen.findByRole('alert')
    expect(pills('Rollen')).toEqual(['Lieferant', 'Kunde'])
  })

  it('Kontaktgruppen keeps the refused pick, and «Neu laden» shows the stored groups again', async () => {
    openPage()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('textbox', { name: 'Kontaktgruppen' }))
    await user.click(await screen.findByRole('option', { name: 'Flotte' }))
    const alert = await screen.findByRole('alert')
    expect(pills('Kontaktgruppen')).toEqual(['Flotte'])
    await user.click(within(alert).getByRole('button', { name: 'Neu laden' }))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    expect(pills('Kontaktgruppen')).toEqual([])
  })
})

describe('Escape leaves a refused text on the stored value (KAN-1699, review)', () => {
  it.each([
    { label: 'Website', typed: 'www.muster.ch' },
    { label: 'Notizen', typed: 'Ruft nur abends an' },
  ])('$label after a refusal that is no stale version: Escape closes the editor and sends nothing', async ({ label, typed }) => {
    const backend = openPage({}, FORBIDDEN)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: `${label} bearbeiten` }))
    await user.type(screen.getByRole('textbox', { name: label }), typed)
    await user.tab()
    expect(within(await screen.findByRole('alert')).queryByRole('button')).toBeNull()
    await user.click(screen.getByRole('textbox', { name: label }))

    await user.keyboard('{Escape}')

    await waitFor(() => expect(screen.queryByRole('textbox', { name: label })).toBeNull())
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByText(typed)).toBeNull()
    expect(backend.callsTo(/^\/contacts\/c1$/, 'PATCH')).toHaveLength(1)
  })
})
