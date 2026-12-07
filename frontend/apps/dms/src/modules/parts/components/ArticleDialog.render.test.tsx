// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import type { PartsArticleRead } from '../../../api/types'
import { ArticleDialog } from './ArticleDialog'
import { article, DEALERSHIP } from '../test/articleFixtures'

// KAN-963 (T4): the article dialog — the default group proposed, what is missing said beside the
// field, prices with P7's basis, a stock article with its storage place, the double asked once,
// and an edit that names only what changed, with If-Match.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const P = `^/dealerships/${DEALERSHIP}/parts`
// A label with an asterisk or a hint icon: matched as a prefix, but «Art» is a prefix of «Artikelnummer».
const field = (label: string) =>
  screen.getByRole('textbox', { name: (name) => name === label || name.startsWith(`${label} `) || name.startsWith(`${label}*`) })

function install(over: { create?: () => unknown; entitlements?: string[] } = {}) {
  return installFakeBackend([
    {
      method: 'GET',
      match: new RegExp(`${P}/units$`),
      handler: () => ({ items: [{ id: 'unit-1', name: 'Stück', takesDecimals: false }, { id: 'unit-2', name: 'Liter', takesDecimals: true }] }),
    },
    {
      method: 'GET',
      match: new RegExp(`${P}/article-groups$`),
      handler: () => ({ items: [{ id: 'group-1', name: 'Ersatzteile', isDefault: true }, { id: 'group-2', name: 'Zubehör', isDefault: false }] }),
    },
    {
      method: 'GET',
      match: new RegExp(`${P}/suppliers$`),
      handler: () => ({ items: [{ contactId: 'contact-9', name: 'Beispiel Autoteile AG', isSupplier: true }], nextCursor: null, total: 1, totalIsEstimate: false }),
    },
    { method: 'GET', match: new RegExp(`^/dealerships/${DEALERSHIP}/locations$`), handler: () => ({ items: [{ id: 'location-1', name: 'Hauptsitz' }] }) },
    {
      method: 'GET',
      match: new RegExp(`^/dealerships/${DEALERSHIP}/setting-areas/parts$`),
      handler: () => ({
        area: 'parts',
        showsLocations: false,
        locations: [],
        settings: [
          {
            declaration: { key: 'parts.prices_entered' },
            dealership: { isSet: true, fitsDeclaration: true, value: { choice: 'gross' }, locationId: null, version: 1 },
            locations: [],
          },
        ],
      }),
    },
    { method: 'POST', match: new RegExp(`${P}/articles$`), handler: over.create ?? (() => article({ kind: 'without_stock', locations: [] })) },
    { method: 'POST', match: new RegExp(`${P}/stock-articles$`), handler: () => article() },
    { method: 'PATCH', match: new RegExp(`${P}/articles/article-1$`), handler: () => article({ name: 'Neu', version: 4 }) },
    { method: 'PUT', match: new RegExp(`${P}/articles/article-1/stock-keeping$`), handler: () => article({ version: 5 }) },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'user-1', dealershipId: DEALERSHIP, firstName: 'Pia', lastName: 'Teile', email: 'pt@example.ch', phone: null, role: 'parts',
          accessRoles: ['parts'], isDealerManager: false, employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' },
        activeDealership: { id: DEALERSHIP, legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: DEALERSHIP, legalName: 'Garage Muster AG' }],
        entitlements: over.entitlements ?? ALL_ENTITLEMENTS,
        writableCapabilities: ['parts_articles'],
      }),
    },
  ])
}

function renderDialog(read?: PartsArticleRead) {
  const onSaved = vi.fn()
  renderWithProviders(<ArticleDialog opened onClose={() => {}} onSaved={onSaved} article={read} />)
  return { onSaved }
}

async function chooseUnit(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(field(t('parts.dialog.unit')))
  await user.click(await screen.findByRole('option', { name }))
}

describe('the article dialog (KAN-963, T4)', () => {
  it('proposes the default group, says what is missing beside the field and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(screen.getAllByText(t('parts.dialog.required')).length).toBe(3)
    expect(backend.callsTo(new RegExp(`${P}/articles$`), 'POST')).toHaveLength(0)
  })

  it('creates an article with its supplier number and prices, the list price kept as P7 says', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.type(field(t('parts.dialog.number')), 'BB-V-1182')
    await user.type(field(t('parts.dialog.name')), 'Bremsbeläge vorne')
    await chooseUnit(user, 'Stück')
    await user.click(field(t('parts.dialog.supplier')))
    await user.click(await screen.findByRole('option', { name: 'Beispiel Autoteile AG' }))
    await user.type(field(t('parts.dialog.supplierNumber')), 'BA-1')
    await user.type(field(t('parts.dialog.listPrice', { entered: t('parts.article.prices.entered.gross') })), '89')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [call] = backend.callsTo(new RegExp(`${P}/articles$`), 'POST')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
    expect(call.body).toMatchObject({
      number: 'BB-V-1182',
      name: 'Bremsbeläge vorne',
      articleGroupId: 'group-1',
      unitId: 'unit-1',
      supplierNumbers: [{ supplierContactId: 'contact-9', number: 'BA-1' }],
      prices: [{ locationId: 'location-1', listPrice: '89', entered: 'gross' }],
      confirmDouble: false,
    })
  })

  it('a stock article goes with its storage place; without the module Parts it cannot be chosen', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.type(field(t('parts.dialog.number')), 'OL-5W30')
    await user.type(field(t('parts.dialog.name')), 'Motoröl')
    await chooseUnit(user, 'Liter')
    await user.click(field(t('parts.dialog.kind')))
    await user.click(await screen.findByRole('option', { name: t('parts.article.kind.stock') }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    // The storage place is required for a stock article.
    expect(screen.getByText(t('parts.dialog.required'))).toBeTruthy()
    await user.type(field(t('parts.dialog.storagePlace')), 'Öllager')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(backend.callsTo(new RegExp(`${P}/stock-articles$`), 'POST')).toHaveLength(1))
    expect(backend.callsTo(new RegExp(`${P}/stock-articles$`), 'POST')[0].body).toMatchObject({
      locations: [{ locationId: 'location-1', storagePlace: 'Öllager' }],
    })
  })

  it('offers no stock article without the module Parts (ADR-258)', async () => {
    const user = userEvent.setup()
    install({ entitlements: ['aftersales'] })
    renderDialog()
    await screen.findByDisplayValue(t('parts.article.kind.without_stock'))
    await user.click(field(t('parts.dialog.kind')))
    expect(screen.queryByRole('option', { name: t('parts.article.kind.stock') })).toBeNull()
  })

  it('asks once about a double and saves it on «Trotzdem speichern»', async () => {
    const user = userEvent.setup()
    let first = true
    const backend = install({
      create: () => {
        if (first) {
          first = false
          return status(409, { error: { code: 'conflict', message: 'double', details: { reason: 'parts_article_double', number: 'BB-1', name: 'Belag' } } })
        }
        return article({ kind: 'without_stock', locations: [] })
      },
    })
    const { onSaved } = renderDialog()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.type(field(t('parts.dialog.number')), 'BB-2')
    await user.type(field(t('parts.dialog.name')), 'Belag')
    await chooseUnit(user, 'Stück')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await user.click(await screen.findByRole('button', { name: t('parts.dialog.saveAnyway') }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const calls = backend.callsTo(new RegExp(`${P}/articles$`), 'POST')
    expect(calls.map((call) => (call.body as { confirmDouble: boolean }).confirmDouble)).toEqual([false, true])
  })

  it('an edit names only what changed, with If-Match', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog(article({ kind: 'without_stock', locations: [], supplierNumbers: [] }))
    const name = await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    await user.clear(name)
    await user.type(name, 'Neu')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [call] = backend.callsTo(new RegExp(`${P}/articles/article-1$`), 'PATCH')
    expect(call.headers.get('If-Match')).toBe('3')
    expect(call.body).toEqual({ confirmDouble: false, name: 'Neu' })
  })

  it('an edit shows the location\'s prices and shelf, and changes only the shelf through «keep on the shelf»', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog(article())
    // The location's figures arrive with the locations.
    expect(await screen.findByDisplayValue('Öllager')).toBeTruthy()
    expect(screen.getByDisplayValue('CHF 14.90')).toBeTruthy()
    const place = screen.getByDisplayValue('Öllager')
    await user.clear(place)
    await user.type(place, 'R1')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    // Nothing of the article's own changed: no PATCH, the shelf with the version shown.
    expect(backend.callsTo(new RegExp(`${P}/articles/article-1$`), 'PATCH')).toHaveLength(0)
    const [put] = backend.callsTo(new RegExp(`${P}/articles/article-1/stock-keeping$`), 'PUT')
    expect(put.headers.get('If-Match')).toBe('3')
    expect(put.body).toEqual({
      locations: [{ locationId: 'location-1', storagePlace: 'R1', minimum: '60.000', target: '200.000', preferredSupplierContactId: 'contact-9' }],
    })
  })

  it('a save with nothing changed says so and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog(article())
    await screen.findByDisplayValue('Öllager')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(t('common.noChanges'))).toBeTruthy()
    expect(backend.calls.filter((call) => call.method !== 'GET')).toHaveLength(0)
  })
})
