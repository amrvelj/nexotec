// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import {
  ALL_ENTITLEMENTS,
  ALL_GATED_CAPABILITIES,
  installFakeBackend,
  status,
  type FakeRoute,
  type RecordedCall,
} from '../../../../test/fakeBackend'
import { REQUEST_LIMIT_MS } from '../../../../api/requestLimits'
import { keyByKey } from '../../../../test/keyByKey'
import { ArticleGroupsPage } from './ArticleGroupsPage'
import { PartsSettingsPage } from './PartsSettingsPage'

// KAN-963 — Verwaltung › Werkstatt: the tabs «Artikelgruppen» (S9) and «Teile» (S10).

const PARTS = '^/dealerships/dealership-1/parts'

const entry = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  id,
  name,
  nameTranslations: {},
  sortOrder: 0,
  version: 1,
  createdAt: '2026-12-04T08:00:00Z',
  ...extra,
})

const GROUPS = [
  // Named in the Betrieb's language; the UI language (German) has its translation (ruling 176).
  entry('g-1', 'Plaquettes de frein', {
    nameTranslations: { de: 'Bremsbeläge' },
    markupPercent: '40.00',
    mayAddWithoutAsking: false,
    pairwise: true,
    version: 3,
    isDefault: true,
    seedCode: null,
    isSample: false,
  }),
  entry('g-2', 'Öl', { markupPercent: null, mayAddWithoutAsking: true, pairwise: false, isDefault: false, seedCode: null, isSample: false }),
  // A group of Nexotec's starting set, still a sample (rulings 213, 219): names only.
  entry('g-3', 'Zubehör', {
    markupPercent: null,
    mayAddWithoutAsking: false,
    pairwise: false,
    isDefault: false,
    seedCode: 'article_group.accessories',
    isSample: true,
  }),
]
const UNITS = [
  // Still Nexotec's sample (ruling 174); «Liter» was changed or confirmed, so it is the Betrieb's own.
  entry('u-1', 'Stück', { takesDecimals: false, seedCode: 'unit.piece', isSample: true }),
  entry('u-2', 'Liter', { takesDecimals: true, seedCode: 'unit.litre', isSample: false, version: 2 }),
]
const RETURN_REASONS = [entry('r-1', 'Falsch geliefert', { kind: 'return' })]

const declaration = (key: string, extra: Record<string, unknown> = {}) => ({
  key,
  area: 'parts',
  module: 'aftersales',
  kind: 'number',
  whenNotSet: 'quiet',
  actsAs: null,
  minimum: '1',
  maximum: '365',
  decimals: 0,
  unit: 'days',
  choices: [],
  checklistItem: false,
  checklistBlocks: null,
  choiceRequires: [],
  divides: null,
  multipleOf: null,
  ...extra,
})
const notSet = { locationId: null, isSet: false, value: null, version: 0, changedAt: null, changedBy: null, fitsDeclaration: true }
const SETTINGS = {
  area: 'parts',
  showsLocations: false,
  locations: [{ id: 'loc-1', name: 'Hauptsitz', isActive: true }],
  settings: [
    {
      declaration: declaration('parts.prices_entered', {
        kind: 'choice',
        // KAN-1268: preset «inkl. MWST», no checklist item.
        whenNotSet: 'acts_as',
        actsAs: { choice: 'gross' },
        minimum: null,
        maximum: null,
        unit: null,
        choices: ['net', 'gross'],
        checklistItem: false,
      }),
      dealership: notSet,
      locations: [],
    },
    { declaration: declaration('parts.not_fitted_days'), dealership: notSet, locations: [] },
  ],
}

function install(options: { canWrite?: boolean; extra?: FakeRoute[] } = {}) {
  const canWrite = options.canWrite ?? true
  return installFakeBackend([
    ...(options.extra ?? []),
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', firstName: 'Anna', lastName: 'Muster', email: 'anna@example.ch' },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        // The desk and the parts store read the row; only the manager writes it.
        writableCapabilities: canWrite
          ? ALL_GATED_CAPABILITIES
          : ALL_GATED_CAPABILITIES.filter(
              (capability) => capability !== 'parts_master_data' && capability !== 'dealership_settings',
            ),
      }),
    },
    { method: 'GET', match: new RegExp(`${PARTS}/article-groups$`), handler: () => ({ items: GROUPS }) },
    { method: 'GET', match: new RegExp(`${PARTS}/units$`), handler: () => ({ items: UNITS }) },
    {
      method: 'GET',
      match: new RegExp(`${PARTS}/reasons$`),
      handler: (req) => ({ items: req.params.get('kind') === 'return' ? RETURN_REASONS : [] }),
    },
    { method: 'GET', match: /^\/dealerships\/dealership-1\/setting-areas\/parts$/, handler: () => SETTINGS },
  ])
}

// Mantine opens a tooltip on focus only under `:focus-visible`, which jsdom does not implement.
const nativeMatches = Element.prototype.matches
afterEach(async () => {
  Element.prototype.matches = nativeMatches
  vi.useRealTimers()
  cleanup()
  await i18n.changeLanguage('de')
})

const calls = (backend: { calls: RecordedCall[] }, method: string, path: RegExp) =>
  backend.calls.filter((call) => call.method === method && path.test(call.pathname))
const table = (key: string) => screen.findByRole('table', { name: i18n.t(key) })

describe('Verwaltung › Werkstatt › Artikelgruppen (KAN-963)', () => {
  it('lists a group in the UI language with its markup and ticks', async () => {
    install()
    renderWithProviders(<ArticleGroupsPage />, { route: '/administration/workshop/article-groups' })
    const groups = await table('partsAdmin.articleGroups.title')
    const brakes = within(groups).getByRole('row', { name: (n) => n.includes('Bremsbeläge') })
    expect(within(groups).queryByText('Plaquettes de frein')).toBeNull()
    expect(within(brakes).getByText('40.00 %')).toBeInTheDocument()
    expect(within(brakes).getByText(i18n.t('partsAdmin.articleGroups.pairwise'))).toBeInTheDocument()
    expect(within(brakes).queryByText(i18n.t('partsAdmin.articleGroups.withoutAsking'))).toBeNull()
    const oil = within(groups).getByRole('row', { name: (n) => n.includes('Öl') })
    // No markup is said, never shown as 0 % (section 5: that source of a price is skipped).
    expect(within(oil).getByText(i18n.t('partsAdmin.articleGroups.noMarkup'))).toBeInTheDocument()
    expect(within(oil).getByText(i18n.t('partsAdmin.articleGroups.withoutAsking'))).toBeInTheDocument()
  })

  it('adds a group with its markup and ticks', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${PARTS}/article-groups$`),
          handler: (req) => entry('g-3', 'Filter', req.body as Record<string, unknown>),
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    await table('partsAdmin.articleGroups.title')
    await user.click(screen.getByRole('button', { name: i18n.t('partsAdmin.articleGroups.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.createTitle') })
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.name')) && !n.includes(' auf ') }), 'Filter')
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.markup')) }), '35.5')
    await user.click(within(dialog).getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.withoutAsking')) }))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'POST', /\/article-groups$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/article-groups$/)[0].body).toEqual({
      name: 'Filter',
      nameTranslations: {},
      markupPercent: '35.50',
      mayAddWithoutAsking: true,
      pairwise: false,
    })
  })

  it('KAN-1719: an answer that comes after its dialog was left closes no dialog opened since', async () => {
    let answer = () => {}
    const backend = install({
      extra: [
        {
          method: 'DELETE', match: new RegExp(`${PARTS}/article-groups/g-2$`),
          handler: () => new Promise((resolve) => (answer = () => resolve(status(204)))),
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    const groups = await table('partsAdmin.articleGroups.title')
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.click(within(groups).getByRole('button', { name: i18n.t('partsAdmin.actions.deleteNamed', { name: 'Öl' }) }))
    const asked = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.deleteTitle') })
    await user.click(within(asked).getByRole('button', { name: i18n.t('partsAdmin.actions.delete') }))
    await waitFor(() => expect(calls(backend, 'DELETE', /\/article-groups\/g-2$/)).toHaveLength(1))
    // The dialog lets go (ADR-466): it is left, and another group's one is opened.
    await act(() => vi.advanceTimersByTimeAsync(REQUEST_LIMIT_MS))
    await user.click(within(asked).getByRole('button', { name: i18n.t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(within(groups).getByRole('button', { name: i18n.t('partsAdmin.actions.deleteNamed', { name: 'Bremsbeläge' }) }))
    await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.deleteTitle') })
    answer()
    await act(() => vi.advanceTimersByTimeAsync(1_000))
    expect(screen.getByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.deleteTitle') })).toBeInTheDocument()
  })

  it('KAN-1719: a new group nobody answered is sent again under the same Idempotency-Key, so there is one', async () => {
    let silent = true
    const backend = install({
      extra: [
        {
          method: 'POST', match: new RegExp(`${PARTS}/article-groups$`),
          handler: (req) => (silent ? new Promise(() => {}) : entry('g-9', 'Filter', req.body as Record<string, unknown>)),
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    await table('partsAdmin.articleGroups.title')
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    await user.click(screen.getByRole('button', { name: i18n.t('partsAdmin.articleGroups.add') }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.createTitle') })
    await user.type(within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.name')) && !n.includes(' auf ') }), 'Filter')
    const save = within(dialog).getByRole('button', { name: i18n.t('common.save') })
    await user.click(save)
    await waitFor(() => expect(calls(backend, 'POST', /\/article-groups$/)).toHaveLength(1))
    await act(() => vi.advanceTimersByTimeAsync(REQUEST_LIMIT_MS))
    expect(await within(dialog).findByText(i18n.t('common.noAnswer.write'))).toBeInTheDocument()
    silent = false
    await user.click(save)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const [first, second] = calls(backend, 'POST', /\/article-groups$/).map((call) => call.headers.get('Idempotency-Key'))
    expect(first).toBeTruthy()
    expect(second).toBe(first)
  })

  it('says what is missing and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ArticleGroupsPage />)
    await table('partsAdmin.articleGroups.title')
    await user.click(screen.getByRole('button', { name: i18n.t('partsAdmin.articleGroups.add') }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    expect(await within(dialog).findByText(i18n.t('partsAdmin.missing.name'))).toBeInTheDocument()
    expect(calls(backend, 'POST', /\/article-groups$/)).toHaveLength(0)
  })

  it('a markup out of its bounds and a lone «-» stay as typed and never clear the stored one (KAN-1714)', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<ArticleGroupsPage />)
    const brakes = within(await table('partsAdmin.articleGroups.title')).getByRole('row', { name: (n) => n.includes('Bremsbeläge') })
    await user.click(within(brakes).getByRole('button', { name: i18n.t('partsAdmin.actions.editNamed', { name: 'Bremsbeläge' }) }))
    const dialog = await screen.findByRole('dialog')
    const markup = within(dialog).getByRole('textbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.markup')) })
    const save = () => user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await keyByKey(user, markup, '-5')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notBetween', { lowest: '0', highest: "9'999.99 %" }))).toBeInTheDocument()
    expect(markup).toHaveValue('-5 %')
    await keyByKey(user, markup, '-')
    await save()
    expect(await within(dialog).findByText(i18n.t('common.notYetANumber'))).toBeInTheDocument()
    expect(calls(backend, 'PATCH', /\/article-groups\//)).toHaveLength(0)
  })

  it('changes only what changed, with If-Match, and offers a reload on a stale version', async () => {
    const user = userEvent.setup()
    let stale = true
    const backend = install({
      extra: [
        {
          method: 'PATCH',
          match: new RegExp(`${PARTS}/article-groups/g-1$`),
          handler: () => {
            if (stale) {
              stale = false
              return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 4, ifMatchVersion: 3 } } })
            }
            return { ...GROUPS[0], pairwise: false, version: 4 }
          },
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    const groups = await table('partsAdmin.articleGroups.title')
    await user.click(within(groups).getByRole('button', { name: i18n.t('partsAdmin.actions.editNamed', { name: 'Bremsbeläge' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.editTitle') })
    await user.click(within(dialog).getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.pairwise')) }))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'PATCH', /\/article-groups\/g-1$/)).toHaveLength(1))
    const patch = calls(backend, 'PATCH', /\/article-groups\/g-1$/)[0]
    expect(patch.body).toEqual({ pairwise: false })
    expect(patch.headers.get('If-Match')).toBe('3')
    // The refusal stays on the dialog; only a reload helps.
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.inlineEdit.reload') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('deletes a group with If-Match after a confirmation', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [{ method: 'DELETE', match: new RegExp(`${PARTS}/article-groups/g-2$`), handler: () => status(204) }],
    })
    renderWithProviders(<ArticleGroupsPage />)
    const groups = await table('partsAdmin.articleGroups.title')
    await user.click(within(groups).getByRole('button', { name: i18n.t('partsAdmin.actions.deleteNamed', { name: 'Öl' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.deleteTitle') })
    expect(within(dialog).getByText(i18n.t('partsAdmin.actions.deleteBody', { name: 'Öl' }))).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('partsAdmin.actions.delete') }))
    await waitFor(() => expect(calls(backend, 'DELETE', /\/article-groups\/g-2$/)).toHaveLength(1))
    expect(calls(backend, 'DELETE', /\/article-groups\/g-2$/)[0].headers.get('If-Match')).toBe('1')
  })

  it('marks the default group and makes another the default with If-Match (rulings 213, 219)', async () => {
    const user = userEvent.setup()
    let groups: Array<Record<string, unknown>> = GROUPS
    const backend = install({
      extra: [
        { method: 'GET', match: new RegExp(`${PARTS}/article-groups$`), handler: () => ({ items: groups }) },
        {
          method: 'POST',
          match: new RegExp(`${PARTS}/article-groups/g-2/default$`),
          handler: () => {
            groups = [
              { ...GROUPS[0], isDefault: false, version: 4 },
              { ...GROUPS[1], isDefault: true, version: 2 },
              GROUPS[2],
            ]
            return groups[1]
          },
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    const table_ = await table('partsAdmin.articleGroups.title')
    const brakes = within(table_).getByRole('row', { name: (n) => n.includes('Bremsbeläge') })
    expect(within(brakes).getByText(i18n.t('partsAdmin.articleGroups.defaultBadge'))).toBeInTheDocument()
    // The default has no «make default» of its own.
    expect(
      within(brakes).queryByRole('button', { name: i18n.t('partsAdmin.articleGroups.makeDefaultNamed', { name: 'Bremsbeläge' }) }),
    ).toBeNull()
    const oil = within(table_).getByRole('row', { name: (n) => n.includes('Öl') })
    expect(within(oil).queryByText(i18n.t('partsAdmin.articleGroups.defaultBadge'))).toBeNull()

    await user.dblClick(within(oil).getByRole('button', { name: i18n.t('partsAdmin.articleGroups.makeDefaultNamed', { name: 'Öl' }) }))
    await waitFor(() => expect(calls(backend, 'POST', /\/article-groups\/g-2\/default$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/article-groups\/g-2\/default$/)[0].headers.get('If-Match')).toBe('1')
    await waitFor(() =>
      expect(
        within(within(table_).getByRole('row', { name: (n) => n.includes('Öl') })).getByText(
          i18n.t('partsAdmin.articleGroups.defaultBadge'),
        ),
      ).toBeInTheDocument(),
    )
  })

  it('marks a group of the starting set as a sample and confirms it with If-Match', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${PARTS}/article-groups/g-3/confirmation$`),
          handler: () => ({ ...GROUPS[2], isSample: false, version: 2 }),
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    const table_ = await table('partsAdmin.articleGroups.title')
    const accessories = within(table_).getByRole('row', { name: (n) => n.includes('Zubehör') })
    expect(within(accessories).getByText(i18n.t('partsAdmin.samples.badge'))).toBeInTheDocument()
    await user.click(within(accessories).getByRole('button', { name: i18n.t('partsAdmin.samples.confirmNamed', { name: 'Zubehör' }) }))
    await waitFor(() => expect(calls(backend, 'POST', /\/article-groups\/g-3\/confirmation$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/article-groups\/g-3\/confirmation$/)[0].headers.get('If-Match')).toBe('1')
  })

  it('says why the default group is not deleted', async () => {
    const user = userEvent.setup()
    install({
      extra: [
        {
          method: 'DELETE',
          match: new RegExp(`${PARTS}/article-groups/g-1$`),
          handler: () =>
            status(409, { error: { code: 'conflict', message: 'default', details: { reason: 'parts_article_group_is_default' } } }),
        },
      ],
    })
    renderWithProviders(<ArticleGroupsPage />)
    const groups = await table('partsAdmin.articleGroups.title')
    await user.click(within(groups).getByRole('button', { name: i18n.t('partsAdmin.actions.deleteNamed', { name: 'Bremsbeläge' }) }))
    const dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.articleGroups.deleteTitle') })
    await user.click(within(dialog).getByRole('button', { name: i18n.t('partsAdmin.actions.delete') }))
    expect(await within(dialog).findByText(i18n.t('apiRefusal.reasons.parts_article_group_is_default'))).toBeInTheDocument()
  })

  it('shows the entries without any write to who may only read', async () => {
    install({ canWrite: false })
    renderWithProviders(<ArticleGroupsPage />)
    const groups = await table('partsAdmin.articleGroups.title')
    expect(screen.getByText(i18n.t('partsAdmin.readOnly'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('partsAdmin.articleGroups.add') })).toBeNull()
    expect(within(groups).queryByRole('button')).toBeNull()
  })

  it('says so when the list cannot be read', async () => {
    install({
      extra: [{ method: 'GET', match: new RegExp(`${PARTS}/article-groups$`), handler: () => status(500, { error: { code: 'internal_error', message: 'boom' } }) }],
    })
    renderWithProviders(<ArticleGroupsPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('partsAdmin.loadError'))
    expect(screen.queryByText('boom')).toBeNull()
  })
})

describe('Verwaltung › Werkstatt › Teile (KAN-963)', () => {
  it('shows the settings rows of the area, the units and the four reason lists', async () => {
    const backend = install()
    renderWithProviders(<PartsSettingsPage />, { route: '/administration/workshop/parts' })
    // P7 and the others: the shared rows of the settings store (KAN-805 criterion 6).
    expect(await screen.findByText(i18n.t('settings.keys.parts.prices_entered.label'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('settings.keys.parts.not_fitted_days.label'))).toBeInTheDocument()
    // KAN-1268: P7 not set reads as its preset.
    expect(screen.getByText(i18n.t('settings.notSet.actsAs', { value: i18n.t('settings.keys.parts.prices_entered.options.gross') }))).toBeInTheDocument()

    const units = await table('partsAdmin.units.title')
    const piece = within(units).getByRole('row', { name: (n) => n.includes('Stück') })
    expect(within(piece).getByText(i18n.t('partsAdmin.units.wholeOnly'))).toBeInTheDocument()
    const litre = within(units).getByRole('row', { name: (n) => n.includes('Liter') })
    expect(within(litre).getByText(i18n.t('partsAdmin.units.decimals'))).toBeInTheDocument()

    // One list per kind, each asked by its kind; an empty one says the reason is typed.
    const returns = await table('partsAdmin.reasons.return.title')
    expect(within(returns).getByText('Falsch geliefert')).toBeInTheDocument()
    await waitFor(() =>
      expect(
        calls(backend, 'GET', /\/parts\/reasons$/)
          .map((call) => call.params.get('kind'))
          .sort(),
      ).toEqual(['close_rest', 'return', 'stock_correction', 'write_off']),
    )
    for (const kind of ['stock_correction', 'close_rest', 'write_off']) {
      const section = screen.getByRole('region', { name: i18n.t(`partsAdmin.reasons.${kind}.title`) })
      expect(await within(section).findByText(i18n.t(`partsAdmin.reasons.${kind}.empty`))).toBeInTheDocument()
    }
    // «Gründe» heads the four lists, each one level below it.
    expect(screen.getByRole('heading', { level: 4, name: i18n.t('partsAdmin.reasons.title') })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 5 }).map((heading) => heading.textContent)).toEqual(
      ['return', 'stock_correction', 'close_rest', 'write_off'].map((kind) => i18n.t(`partsAdmin.reasons.${kind}.title`)),
    )
    // The reason lists share one note; no list asks for a text the bundles do not hold.
    expect(screen.getAllByText(i18n.t('partsAdmin.reasons.note'))).toHaveLength(1)
    expect(within(document.body).queryByText(/MISSING I18N KEY/)).not.toBeInTheDocument()
  })

  // KAN-1294 (Anto, 2026-12-24, option 1): why prices open «inkl. MWST», beside P7's name.
  const P7_HINT = {
    de: 'Artikelpreise sind üblicherweise inkl. MWST erfasst; das ist voreingestellt. Bei jedem Preis können Sie später den Betrag mit oder ohne MWST eintippen, Nexotec rechnet den anderen aus.',
    fr: "Les prix des articles sont généralement saisis TVA incluse ; c'est le réglage par défaut. Pour chaque prix, vous pourrez ensuite saisir le montant avec ou sans TVA, Nexotec calcule l'autre.",
    it: "I prezzi degli articoli sono di solito inseriti IVA inclusa; è l'impostazione predefinita. Per ogni prezzo potrà poi inserire l'importo con o senza IVA, Nexotec calcola l'altro.",
    en: 'Article prices are usually entered with VAT; this is preset. For each price you can later type the amount with or without VAT, and Nexotec works out the other.',
  }
  const p7Name = async () =>
    (await screen.findByText(i18n.t('settings.keys.parts.prices_entered.label'))).closest('td') as HTMLElement

  it.each(Object.entries(P7_HINT))('explains P7 beside its name on hover and to a screen reader (%s)', async (lng, sentence) => {
    await i18n.changeLanguage(lng)
    install()
    renderWithProviders(<PartsSettingsPage />, { route: '/administration/workshop/parts' })
    const name = await p7Name()
    expect(within(name).getByText(sentence)).toHaveStyle({ position: 'absolute', width: '1px' })
    await userEvent.hover(within(name).getByRole('img', { name: i18n.t('common.fieldHintIcon') }))
    expect(await screen.findByRole('tooltip')).toHaveTextContent(sentence)
    // No other setting of the area carries an explanation.
    const other = screen.getByText(i18n.t('settings.keys.parts.not_fitted_days.label')).closest('td') as HTMLElement
    expect(within(other).queryByRole('img')).toBeNull()
  })

  it('shows P7\'s explanation on keyboard focus, to who may only read too', async () => {
    Element.prototype.matches = function (this: Element, selector: string) {
      return selector === ':focus-visible' ? document.activeElement === this : nativeMatches.call(this, selector)
    } as typeof Element.prototype.matches
    install({ canWrite: false })
    renderWithProviders(<PartsSettingsPage />)
    const icon = within(await p7Name()).getByRole('img', { name: i18n.t('common.fieldHintIcon') })
    const user = userEvent.setup()
    while (document.activeElement !== icon) {
      await user.tab()
      if (document.activeElement === document.body) break
    }
    expect(icon).toHaveFocus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent(P7_HINT.de)
  })

  it('adds a reason under its kind and a unit with «nimmt Dezimalstellen»', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [
        { method: 'POST', match: new RegExp(`${PARTS}/reasons$`), handler: (req) => entry('r-9', 'x', req.body as Record<string, unknown>) },
        { method: 'POST', match: new RegExp(`${PARTS}/units$`), handler: (req) => entry('u-9', 'x', req.body as Record<string, unknown>) },
      ],
    })
    renderWithProviders(<PartsSettingsPage />)
    const writeOff = await screen.findByRole('region', { name: i18n.t('partsAdmin.reasons.write_off.title') })
    await user.click(await within(writeOff).findByRole('button', { name: i18n.t('partsAdmin.reasons.write_off.add') }))
    let dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.reasons.write_off.createTitle') })
    await user.type(within(dialog).getAllByRole('textbox')[0], 'Beschädigt')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'POST', /\/parts\/reasons$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/parts\/reasons$/)[0].body).toEqual({
      kind: 'write_off',
      name: 'Beschädigt',
      nameTranslations: {},
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

    const units = screen.getByRole('region', { name: i18n.t('partsAdmin.units.title') })
    await user.click(within(units).getByRole('button', { name: i18n.t('partsAdmin.units.add') }))
    dialog = await screen.findByRole('dialog', { name: i18n.t('partsAdmin.units.createTitle') })
    await user.type(within(dialog).getAllByRole('textbox')[0], 'Kilogramm')
    await user.click(within(dialog).getByRole('checkbox', { name: (n) => n.startsWith(i18n.t('partsAdmin.entryDialog.takesDecimals')) }))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('common.save') }))
    await waitFor(() => expect(calls(backend, 'POST', /\/parts\/units$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/parts\/units$/)[0].body).toEqual({
      name: 'Kilogramm',
      nameTranslations: {},
      takesDecimals: true,
    })
  })

  it('marks a unit of the starting set as a sample and confirms it with If-Match', async () => {
    const user = userEvent.setup()
    let units: Array<Record<string, unknown>> = UNITS
    const backend = install({
      extra: [
        { method: 'GET', match: new RegExp(`${PARTS}/units$`), handler: () => ({ items: units }) },
        {
          method: 'POST',
          match: new RegExp(`${PARTS}/units/u-1/confirmation$`),
          handler: () => {
            units = [{ ...UNITS[0], isSample: false, version: 2 }, UNITS[1]]
            return units[0]
          },
        },
      ],
    })
    renderWithProviders(<PartsSettingsPage />)
    const table_ = await table('partsAdmin.units.title')
    const section = screen.getByRole('region', { name: i18n.t('partsAdmin.units.title') })
    expect(within(section).getByText(i18n.t('partsAdmin.samples.note'))).toBeInTheDocument()
    const piece = within(table_).getByRole('row', { name: (n) => n.includes('Stück') })
    expect(within(piece).getByText(i18n.t('partsAdmin.samples.badge'))).toBeInTheDocument()
    const litre = within(table_).getByRole('row', { name: (n) => n.includes('Liter') })
    expect(within(litre).queryByText(i18n.t('partsAdmin.samples.badge'))).toBeNull()
    expect(within(litre).queryByRole('button', { name: i18n.t('partsAdmin.samples.confirmNamed', { name: 'Liter' }) })).toBeNull()

    // A double click is one confirmation: the second would carry a stale version.
    await user.dblClick(within(piece).getByRole('button', { name: i18n.t('partsAdmin.samples.confirmNamed', { name: 'Stück' }) }))
    await waitFor(() => expect(calls(backend, 'POST', /\/units\/u-1\/confirmation$/)).toHaveLength(1))
    expect(calls(backend, 'POST', /\/units\/u-1\/confirmation$/)[0].headers.get('If-Match')).toBe('1')
    // The list is read again: no sample is left, so the mark and the note are gone.
    await waitFor(() => expect(within(section).queryByText(i18n.t('partsAdmin.samples.badge'))).toBeNull())
    expect(within(section).queryByText(i18n.t('partsAdmin.samples.note'))).toBeNull()
  })

  it('says so when a confirmation is refused and shows the list as it now is', async () => {
    const user = userEvent.setup()
    const backend = install({
      extra: [
        {
          method: 'POST',
          match: new RegExp(`${PARTS}/units/u-1/confirmation$`),
          handler: () =>
            status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 2, ifMatchVersion: 1 } } }),
        },
      ],
    })
    renderWithProviders(<PartsSettingsPage />)
    const section = await screen.findByRole('region', { name: i18n.t('partsAdmin.units.title') })
    await user.click(await within(section).findByRole('button', { name: i18n.t('partsAdmin.samples.confirmNamed', { name: 'Stück' }) }))
    expect(await within(section).findByRole('alert')).toBeInTheDocument()
    await waitFor(() => expect(calls(backend, 'GET', /\/parts\/units$/).length).toBeGreaterThan(1))
  })

  it('offers no confirmation to who may only read', async () => {
    install({ canWrite: false })
    renderWithProviders(<PartsSettingsPage />)
    const units = await table('partsAdmin.units.title')
    expect(within(units).getByText(i18n.t('partsAdmin.samples.badge'))).toBeInTheDocument()
    expect(within(units).queryByRole('button')).toBeNull()
  })
})
