// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../test/fakeBackend'
import i18n from '../i18n'
import type { StandardTextRead, StandardTextTargetRead } from '../api/types'
import { StandardTextEditor } from '../components/standardTexts/StandardTextEditor'
import { groupTexts } from '../components/standardTexts/standardTextModel'
import { StandardTextsPage } from './StandardTextsPage'

// jsdom has no layout, so TanStack Virtual windows the library's grid down
// to zero rows; render every row instead (as BrandsAdmin's test does).
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

// KAN-208 — Dealer Administration › Standard texts: the library by category
// (seeds labelled «Vorlage — bitte prüfen»), the editor with language tabs,
// only the placeholders the text's target offers, a preview through the
// server's renderer that says why a token cannot print, the adaptation of a
// seed, the "seed changed — review yours" flag and the per-category gate.

const row = (overrides: Record<string, unknown>) => ({
  id: 'seed-intro-de',
  dealershipId: null,
  locationId: null,
  scope: 'dealership',
  code: 'offer.intro.standard',
  category: 'document',
  appliesTo: 'offer',
  slot: 'intro',
  language: 'de',
  title: 'Einleitung der Offerte',
  body: 'Vielen Dank für Ihr Interesse.',
  source: 'platform_seed',
  overriddenFromId: null,
  seedChanged: false,
  isDefault: true,
  active: true,
  sortOrder: 10,
  templateApproved: false,
  providerTemplateId: null,
  version: 1,
  updatedAt: '2026-10-31T10:00:00Z',
  ...overrides,
})

const SEEDS = [
  row({}),
  row({ id: 'seed-intro-fr', language: 'fr', title: "Introduction de l'offre", body: 'Nous vous remercions.' }),
  row({ id: 'seed-intro-it', language: 'it', title: "Introduzione dell'offerta", body: 'La ringraziamo.' }),
  row({ id: 'seed-intro-en', language: 'en', title: 'Offer introduction', body: 'Thank you.' }),
  row({ id: 'seed-footer-de', code: 'offer.footer.validity', slot: 'footer', title: 'Gültigkeit der Offerte', body: 'Gültig ab {{document.date}}.' }),
  row({ id: 'seed-mail-de', code: 'email.offer_sent', category: 'email', slot: 'body', title: 'Offerte versandt', body: '{{customer.salutation}}' }),
]

const REGISTRY = {
  placeholders: ['dealership.name', 'location.phone', 'customer.salutation', 'vehicle.make_model', 'document.number', 'document.date', 'user.full_name', 'payment.due_date'],
  targets: [
    {
      category: 'document',
      appliesTo: 'offer',
      slots: ['header', 'intro', 'terms', 'closing', 'footer'],
      alwaysOnSlots: [],
      placeholders: ['dealership.name', 'location.phone', 'vehicle.make_model', 'document.number', 'document.date', 'user.full_name'],
    },
    { category: 'document', appliesTo: 'contract', slots: ['warranty', 'title_retention'], alwaysOnSlots: ['title_retention'], placeholders: ['document.number'] },
    { category: 'email', appliesTo: 'offer', slots: ['body'], alwaysOnSlots: [], placeholders: ['dealership.name', 'customer.salutation'] },
  ],
}

const RETENTION = row({ id: 'seed-retention-de', code: 'contract.title_retention.standard', appliesTo: 'contract', slot: 'title_retention', body: 'Bleibt Eigentum.' })

/** The editor alone, on the German wording of one contract text. */
const editorProps = (text: ReturnType<typeof row>) => ({
  opened: true,
  onClose: () => {},
  dealershipId: 'dealership-1',
  category: 'document' as const,
  entry: groupTexts([text as unknown as StandardTextRead])[0],
  targets: REGISTRY.targets.filter((target) => target.category === 'document') as unknown as StandardTextTargetRead[],
  writable: true,
  uiLanguage: 'de' as const,
  onSaved: () => {},
})

const ALL = ['document', 'email', 'sms', 'whatsapp', 'internal_note', 'workshop']

function routes({ items = SEEDS, writable = ALL, extra = [] }: { items?: unknown[]; writable?: string[]; extra?: FakeRoute[] } = {}): FakeRoute[] {
  return [
    ...extra,
    { method: 'GET', match: /\/dealerships\/dealership-1\/standard-texts$/, handler: () => ({ items, writableCategories: writable }) },
    { method: 'GET', match: /\/standard-text-registry$/, handler: () => REGISTRY },
    {
      method: 'POST',
      match: /\/dealerships\/dealership-1\/standard-text-previews$/,
      handler: (req) => ({ text: String((req.body as { body: string }).body).replace('{{document.date}}', '31.10.2026') }),
    },
  ]
}

/** The library's grid once its rows are in: it is drawn while the library loads (KAN-1207), so it is found first,
 * then waited on until it holds rows. */
async function loadedTable(name = 'Dokumente') {
  const table = await screen.findByRole('table', { name })
  await waitFor(() => expect(table).not.toHaveAttribute('aria-rowcount', '0'))
  return table
}

/** KAN-516 — a text opens from its row menu (ADR-061): «Bearbeiten», or
 * «Ansehen» in a category the user may not write. */
async function openFromRowMenu(user: ReturnType<typeof userEvent.setup>, title: string, item: 'Bearbeiten' | 'Ansehen' = 'Bearbeiten') {
  const table = await loadedTable()
  const line = within(table).getByText(title).closest('[role="row"]') as HTMLElement
  await user.click(within(line).getByRole('button', { name: 'Zeilenaktionen' }))
  await user.click(await screen.findByRole('menuitem', { name: item }))
  return within(await screen.findByRole('dialog'))
}

const openEditor = (user: ReturnType<typeof userEvent.setup>, title: string) => openFromRowMenu(user, title)

/** The titles down the grid, in the order shown. */
function titlesShown(table: HTMLElement): string[] {
  return within(table)
    .getAllByRole('row')
    .slice(1)
    .map((line) => within(line).getAllByRole('cell')[0].textContent ?? '')
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('StandardTextsPage (KAN-208)', () => {
  it('lists the library by category with the templates labelled for review', async () => {
    installFakeBackend(routes())
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })

    const table = await loadedTable()
    expect(within(table).getByText('Einleitung der Offerte')).toBeInTheDocument()
    expect(within(table).getByText('Gültigkeit der Offerte')).toBeInTheDocument()
    expect(within(table).getAllByText('Vorlage — bitte prüfen')).toHaveLength(2)
    // One entry per code, its four languages beside it — not one line per language.
    expect(within(table).getAllByRole('row')).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Dokumente, 2' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'E-Mail, 1' })).toBeInTheDocument()
    expect(screen.getByText(/keine Rechtsberatung/)).toBeInTheDocument()
  })

  it('offers only the target’s placeholders, previews on sample data and adapts a seed per language', async () => {
    const backend = installFakeBackend(
      routes({
        extra: [
          {
            method: 'POST',
            match: /\/standard-texts\/document$/,
            handler: (req) => row({ ...(req.body as object), id: 'own-1', dealershipId: 'dealership-1', source: 'dealer', overriddenFromId: 'seed-intro-fr' }),
          },
        ],
      }),
    )
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    const dialog = await openEditor(user, 'Einleitung der Offerte')

    expect(dialog.getByRole('tab', { name: 'Deutsch' })).toBeInTheDocument()
    expect(dialog.getByRole('tab', { name: 'Italienisch' })).toBeInTheDocument()
    const placeholders = within(dialog.getByRole('group', { name: 'Platzhalter einfügen' }))
    expect(placeholders.getByRole('button', { name: 'Dokumentdatum' })).toBeInTheDocument()
    // The offer document has no payment due date and no salutation.
    expect(placeholders.queryByRole('button', { name: 'Zahlungsfrist' })).toBeNull()
    expect(placeholders.queryByRole('button', { name: 'Anrede' })).toBeNull()
    expect(dialog.getByText('Vorlage — bitte prüfen')).toBeInTheDocument()

    // The French tab, a placeholder inserted, the preview from the server's renderer.
    await user.click(dialog.getByRole('tab', { name: 'Französisch' }))
    const body = dialog.getByRole('textbox', { name: 'Text' })
    expect(body).toHaveValue('Nous vous remercions.')
    await user.click(body)
    await user.keyboard('{End} ')
    await user.click(placeholders.getByRole('button', { name: 'Dokumentdatum' }))
    expect(body).toHaveValue('Nous vous remercions. {{document.date}}')
    expect(await dialog.findByText('Nous vous remercions. 31.10.2026', {}, { timeout: 3000 })).toBeInTheDocument()

    await user.click(dialog.getByRole('button', { name: 'Als eigenen Text übernehmen' }))
    await waitFor(() => expect(backend.callsTo(/\/standard-texts\/document$/, 'POST')).toHaveLength(1))
    const [post] = backend.callsTo(/\/standard-texts\/document$/, 'POST')
    expect(post.body).toMatchObject({ code: 'offer.intro.standard', language: 'fr', body: 'Nous vous remercions. {{document.date}}' })
    expect(post.headers.get('Idempotency-Key')).toBeTruthy()
    const previews = backend.callsTo(/\/standard-text-previews$/, 'POST')
    expect(previews.at(-1)?.body).toMatchObject({ category: 'document', appliesTo: 'offer', language: 'fr' })
  })

  it('says why a token cannot print, never the raw token', async () => {
    installFakeBackend(
      routes({
        extra: [
          {
            method: 'POST',
            match: /\/standard-text-previews$/,
            handler: () =>
              status(422, {
                error: {
                  code: 'unprocessable_entity',
                  message: 'x',
                  details: { reason: 'standard_text_placeholder_unresolved', placeholders: [{ token: 'payment.due_date', problem: 'not_valid_here' }] },
                },
              }),
          },
        ],
      }),
    )
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    const dialog = await openEditor(user, 'Gültigkeit der Offerte')

    const preview = dialog.getByRole('region', { name: 'Vorschau' })
    expect(await within(preview).findByText('Hier nicht verfügbar: {{payment.due_date}}', {}, { timeout: 3000 })).toBeInTheDocument()
    expect(within(preview).getByText('Dieser Text kann so nicht gedruckt werden:')).toBeInTheDocument()
  })

  it('flags an adaptation whose template changed and records the review with If-Match', async () => {
    const own = row({ id: 'own-de', dealershipId: 'dealership-1', source: 'dealer', overriddenFromId: 'seed-intro-de', seedChanged: true, body: 'Grüezi.', version: 3 })
    const backend = installFakeBackend(
      routes({
        items: [...SEEDS, own],
        extra: [{ method: 'PATCH', match: /\/standard-texts\/document\/own-de$/, handler: () => ({ ...own, seedChanged: false, version: 4 }) }],
      }),
    )
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })

    const table = await loadedTable()
    expect(within(table).getByText('Angepasst')).toBeInTheDocument()
    expect(within(table).getByText('Vorlage geändert — bitte prüfen')).toBeInTheDocument()
    const dialog = await openEditor(user, 'Einleitung der Offerte')
    expect(dialog.getByText('Die Vorlage wurde geändert — bitte prüfen Sie Ihren Text')).toBeInTheDocument()
    expect(dialog.getByLabelText('Aktuelle Vorlage')).toHaveTextContent('Vielen Dank für Ihr Interesse.')
    expect(dialog.getByRole('textbox', { name: 'Text' })).toHaveValue('Grüezi.')

    await user.click(dialog.getByRole('button', { name: 'Als geprüft markieren' }))
    await waitFor(() => expect(backend.callsTo(/\/own-de$/, 'PATCH')).toHaveLength(1))
    const [patch] = backend.callsTo(/\/own-de$/, 'PATCH')
    expect(patch.body).toEqual({ seedReviewed: true })
    expect(patch.headers.get('If-Match')).toBe('3')
  })

  // KAN-847 (Anto, 28.11.2026, option 1) — «Speichern» is never held back: an emptied text and an
  // unchanged adaptation are said on save, and nothing is sent.
  it('saving an emptied text, or an adaptation left unchanged, says why and sends nothing', async () => {
    const own = row({ id: 'own-de', dealershipId: 'dealership-1', source: 'dealer', overriddenFromId: 'seed-intro-de', body: 'Grüezi.', version: 3 })
    const backend = installFakeBackend(routes({ items: [...SEEDS, own] }))
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    const dialog = await openEditor(user, 'Einleitung der Offerte')
    const save = dialog.getByRole('button', { name: 'Speichern' })

    expect(save).toBeEnabled()
    await user.click(save)
    expect(await dialog.findByText('Der Text ist unverändert — es gibt nichts zu speichern.')).toBeInTheDocument()

    await user.clear(dialog.getByRole('textbox', { name: 'Text' }))
    await user.click(save)
    expect(await dialog.findByText('Geben Sie den Text ein.')).toBeInTheDocument()
    expect(dialog.queryByText('Der Text ist unverändert — es gibt nichts zu speichern.')).toBeNull()

    expect(backend.calls.filter((call) => call.method === 'POST' && /\/standard-texts\//.test(call.pathname))).toHaveLength(0)
    expect(backend.calls.filter((call) => call.method === 'PATCH')).toHaveLength(0)
  })

  // KAN-847 review: a successful save is the new baseline — «unverändert» from an earlier
  // attempt must not show beside «Gespeichert».
  it('after an «unverändert» refusal, an edited text saves and no stale sentence remains', async () => {
    const own = row({ id: 'own-de', dealershipId: 'dealership-1', source: 'dealer', overriddenFromId: 'seed-intro-de', body: 'Grüezi.', version: 3 })
    let items: unknown[] = [...SEEDS, own]
    const backend = installFakeBackend(
      routes({
        items: undefined,
        extra: [
          { method: 'GET', match: /\/dealerships\/dealership-1\/standard-texts$/, handler: () => ({ items, writableCategories: ALL }) },
          {
            method: 'PATCH',
            match: /\/standard-texts\/document\/own-de$/,
            handler: (req) => {
              const saved = { ...own, body: (req.body as { body: string }).body, version: 4 }
              items = [...SEEDS, saved]
              return saved
            },
          },
        ],
      }),
    )
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    const dialog = await openEditor(user, 'Einleitung der Offerte')
    const save = dialog.getByRole('button', { name: 'Speichern' })

    await user.click(save)
    expect(await dialog.findByText('Der Text ist unverändert — es gibt nichts zu speichern.')).toBeInTheDocument()

    await user.type(dialog.getByRole('textbox', { name: 'Text' }), ' Willkommen.')
    await user.click(save)
    await waitFor(() => expect(backend.callsTo(/\/own-de$/, 'PATCH')).toHaveLength(1))
    expect(await dialog.findByText('Gespeichert.')).toBeInTheDocument()
    expect(dialog.queryByText('Der Text ist unverändert — es gibt nichts zu speichern.')).toBeNull()
  })

  // KAN-1670 (Anto) — a text for a position every Kaufvertrag prints has no way off; one that is off already goes on again.
  it.each([
    ['de', 'Aktiv', 'Diese Position steht auf jedem Kaufvertrag. Texte dafür können nicht ausgeschaltet werden.'],
    ['fr', 'Actif', 'Cette position figure sur chaque contrat de vente. Ses textes ne peuvent pas être désactivés.'],
    ['it', 'Attivo', 'Questa posizione figura su ogni contratto di vendita. I suoi testi non possono essere disattivati.'],
    ['en', 'Active', 'This position is on every purchase contract. Its texts cannot be switched off.'],
  ])('locks «Aktiv» with the reason on a text every contract prints (%s)', async (language, label, reason) => {
    installFakeBackend(routes())
    await i18n.changeLanguage(language)
    renderWithProviders(<StandardTextEditor {...editorProps(RETENTION)} />)

    const active = await screen.findByRole('switch', { name: label })
    expect(active).toBeChecked()
    expect(active).toBeDisabled()
    expect(active).toHaveAccessibleDescription(reason)
  })

  // «Aktiv» is locked on, so a contract without its text is mended at the second switch: both messages name it.
  it.each(['de', 'fr', 'it', 'en'])('names both switches where a contract has no text to print (%s)', async (language) => {
    await i18n.changeLanguage(language)
    for (const key of ['apiRefusal.reasons.contract_text_missing', 'contractDetail.terms.missing']) {
      expect(i18n.t(key)).toContain(i18n.t('standardTexts.fields.active'))
      expect(i18n.t(key)).toContain(i18n.t('standardTexts.fields.isDefault'))
    }
  })

  it('switches a text that is off already on again, and any other text off', async () => {
    const off = row({ ...RETENTION, id: 'own-retention', dealershipId: 'dealership-1', source: 'dealer', active: false, version: 2 })
    const backend = installFakeBackend(
      routes({ extra: [{ method: 'PATCH', match: /\/own-retention$/, handler: () => ({ ...off, active: true, version: 3 }) }] }),
    )
    const user = userEvent.setup()
    const { unmount } = renderWithProviders(<StandardTextEditor {...editorProps(off)} />)
    const active = await screen.findByRole('switch', { name: 'Aktiv' })
    expect(active).toBeEnabled()
    expect(active).not.toHaveAccessibleDescription()
    await user.click(active)
    await user.click(screen.getByRole('button', { name: 'Speichern' }))
    await waitFor(() => expect(backend.callsTo(/\/own-retention$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/\/own-retention$/, 'PATCH')[0].body).toMatchObject({ active: true })
    expect(active).toBeDisabled()
    unmount()

    renderWithProviders(<StandardTextEditor {...editorProps(row({ ...RETENTION, code: 'contract.warranty.own', slot: 'warranty' }))} />)
    const other = await screen.findByRole('switch', { name: 'Aktiv' })
    await user.click(other)
    expect(other).not.toBeChecked()
  })

  it('offers writes only in the categories the user may write (FR-A-28)', async () => {
    installFakeBackend(routes({ writable: ['email'] }))
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })

    const table = await loadedTable()
    expect(screen.getByText('Sie können die Texte dieser Kategorie lesen, aber nicht ändern.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Neuer Text' })).toBeNull()
    expect(within(table).getByText('Einleitung der Offerte')).toBeInTheDocument()
    const dialog = await openFromRowMenu(user, 'Einleitung der Offerte', 'Ansehen')
    expect(dialog.queryByRole('button', { name: 'Als eigenen Text übernehmen' })).toBeNull()
    expect(dialog.queryByRole('group', { name: 'Platzhalter einfügen' })).toBeNull()
    expect(dialog.getByRole('textbox', { name: 'Text' })).toHaveAttribute('readonly')
    await user.click(dialog.getByRole('button', { name: 'Abbrechen' }))

    await user.click(screen.getByRole('button', { name: 'E-Mail, 1' }))
    expect(await screen.findByRole('button', { name: 'Neuer Text' })).toBeInTheDocument()
  })

  it('sorts the library in the browser, the sort in the URL, without asking the API again (KAN-516)', async () => {
    const backend = installFakeBackend(routes())
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts?category=document' })

    const table = await loadedTable()
    // No sort: the library's own order (use, then position: footer before intro).
    expect(titlesShown(table)).toEqual(['Gültigkeit der Offerte', 'Einleitung der Offerte'])
    const reads = backend.callsTo(/\/standard-texts$/, 'GET').length

    const heading = within(table).getByRole('columnheader', { name: 'Bezeichnung' })
    await user.click(heading)
    expect(heading).toHaveAttribute('aria-sort', 'ascending')
    expect(titlesShown(table)).toEqual(['Einleitung der Offerte', 'Gültigkeit der Offerte'])
    await user.click(heading)
    expect(heading).toHaveAttribute('aria-sort', 'descending')
    expect(titlesShown(table)).toEqual(['Gültigkeit der Offerte', 'Einleitung der Offerte'])
    expect(backend.callsTo(/\/standard-texts$/, 'GET')).toHaveLength(reads)
  })

  it('reads a pasted sort from the URL and keeps it across the category tabs', async () => {
    installFakeBackend(routes())
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts?sort=title:asc' })

    const table = await loadedTable()
    expect(titlesShown(table)).toEqual(['Einleitung der Offerte', 'Gültigkeit der Offerte'])
    await user.click(screen.getByRole('button', { name: 'E-Mail, 1' }))
    expect(within(await screen.findByRole('table', { name: 'E-Mail' })).getByRole('columnheader', { name: 'Bezeichnung' })).toHaveAttribute(
      'aria-sort',
      'ascending',
    )
  })

  it('offers its stored fields as columns under «Ansicht», the code and last change hidden by default (ADR-060)', async () => {
    installFakeBackend(routes())
    const user = userEvent.setup()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })

    const table = await loadedTable()
    const headings = within(table).getAllByRole('columnheader').map((h) => h.textContent)
    expect(headings).toEqual(expect.arrayContaining(['Bezeichnung', 'Verwendet für', 'Position', 'Herkunft', 'Sprachen', 'Standard']))
    expect(headings).not.toContain('Code')
    expect(within(table).queryByText('offer.intro.standard')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Ansicht' }))
    await user.click(await screen.findByRole('checkbox', { name: 'Code' }))
    expect(await within(table).findByText('offer.intro.standard')).toBeInTheDocument()
  })
})
