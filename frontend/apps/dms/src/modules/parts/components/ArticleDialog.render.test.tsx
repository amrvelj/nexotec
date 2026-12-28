// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status } from '../../../test/fakeBackend'
import type { PartsArticleRead } from '../../../api/types'
import { ArticleDialog } from './ArticleDialog'
import { keyByKey } from '../../../test/keyByKey'
import { article, DEALERSHIP, location } from '../test/articleFixtures'

// KAN-963 (T4): the article dialog — the default group proposed, what is missing said beside the
// field, prices with P7's basis, a stock article with its storage place, the double asked once,
// and an edit that names only what changed, with If-Match.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const P = `^/dealerships/${DEALERSHIP}/parts`
// A label with an asterisk or a hint icon: matched as a prefix, but «Art» is a prefix of «Artikelnummer».
const field = (label: string) =>
  screen.getByRole('textbox', { name: (name) => name === label || name.startsWith(`${label} `) || name.startsWith(`${label}*`) })

function install(over: { create?: () => unknown; put?: () => unknown; entitlements?: string[]; locations?: { id: string; name: string }[] | (() => unknown); p7?: 'net' | 'gross' | null } = {}) {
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
      handler: () => ({
        items: [
          { contactId: 'contact-9', name: 'Beispiel Autoteile AG', isSupplier: true },
          { contactId: 'contact-8', name: 'Zweite Teile GmbH', isSupplier: true },
        ],
        nextCursor: null,
        total: 2,
        totalIsEstimate: false,
      }),
    },
    { method: 'GET', match: new RegExp(`^/dealerships/${DEALERSHIP}/locations$`), handler: typeof over.locations === 'function' ? over.locations : () => ({ items: (over.locations as { id: string; name: string }[] | undefined) ?? [{ id: 'location-1', name: 'Hauptsitz' }] }) },
    // KAN-914: P7 through Parts' own read — nothing here answers the settings store's routes.
    { method: 'GET', match: new RegExp(`${P}/price-entry$`), handler: () => ({ entered: over.p7 ?? 'gross' }) },
    { method: 'GET', match: new RegExp(`^/dealerships/${DEALERSHIP}$`), handler: () => ({ id: DEALERSHIP, vatRate: '8.10' }) },
    { method: 'POST', match: new RegExp(`${P}/articles$`), handler: over.create ?? (() => article({ kind: 'without_stock', locations: [] })) },
    { method: 'POST', match: new RegExp(`${P}/stock-articles$`), handler: () => article() },
    { method: 'PATCH', match: new RegExp(`${P}/articles/article-1$`), handler: () => article({ name: 'Neu', version: 4 }) },
    { method: 'PUT', match: new RegExp(`${P}/articles/article-1/stock-keeping$`), handler: over.put ?? (() => article({ version: 5 })) },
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
  const onClose = vi.fn()
  renderWithProviders(<ArticleDialog opened onClose={onClose} onSaved={onSaved} article={read} />)
  return { onSaved, onClose }
}

const save = (user: ReturnType<typeof userEvent.setup>) => user.click(screen.getByRole('button', { name: t('common.save') }))
const writes = (backend: ReturnType<typeof install>) => backend.calls.filter((call) => call.method !== 'GET')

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
      prices: [{ locationId: 'location-1', listPrice: '89', listPriceEntered: 'gross' }],
      confirmDouble: false,
    })
  })

  it('KAN-1268: P7 not set opens each price «inkl. MWST»; a price typed net is sent as net and its kept figure previewed', async () => {
    const user = userEvent.setup()
    const backend = install({ p7: null })
    const { onSaved } = renderDialog(article({ kind: 'without_stock', locations: [] }))
    await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    const gross = t('parts.article.prices.entered.gross')
    const net = t('parts.article.prices.entered.net')
    // Both open on P7's preset side.
    const listSide = await screen.findByRole('radiogroup', { name: t('parts.dialog.sideLabel', { price: t('parts.dialog.listPriceName') }) })
    const manualSide = screen.getByRole('radiogroup', { name: t('parts.dialog.sideLabel', { price: t('parts.dialog.manualPriceName') }) })
    expect((within(listSide).getByRole('radio', { name: gross }) as HTMLInputElement).checked).toBe(true)
    expect((within(manualSide).getByRole('radio', { name: gross }) as HTMLInputElement).checked).toBe(true)

    await user.type(field(t('parts.dialog.listPrice', { entered: gross })), '30')
    await user.click(within(manualSide).getByRole('radio', { name: net }))
    await user.type(field(t('parts.dialog.manualPrice', { entered: net })), '19')
    // 19.00 net at 8.1 % is 20.539, kept as 20.54 with VAT.
    expect(screen.getByText(t('parts.dialog.keptAs', { amount: "CHF 20.54", entered: gross }))).toBeTruthy()
    await save(user)

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [patch] = backend.callsTo(new RegExp(`${P}/articles/article-1$`), 'PATCH')
    expect(patch.body).toMatchObject({
      prices: [{ locationId: 'location-1', listPrice: '30', listPriceEntered: 'gross', manualPrice: '19', manualPriceEntered: 'net' }],
    })
  })

  it('KAN-1268: a stored price opens on its stored side; flipping the side alone sends the figure again on the new side', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog(article())
    const listSide = await screen.findByRole('radiogroup', { name: t('parts.dialog.sideLabel', { price: t('parts.dialog.listPriceName') }) })
    expect((within(listSide).getByRole('radio', { name: t('parts.article.prices.entered.gross') }) as HTMLInputElement).checked).toBe(true)
    await user.click(within(listSide).getByRole('radio', { name: t('parts.article.prices.entered.net') }))
    // The stored CHF 14.90 now said to be net is kept as 16.11 with VAT (14.90 × 1.081 = 16.1069).
    expect(screen.getByText(t('parts.dialog.keptAs', { amount: 'CHF 16.11', entered: t('parts.article.prices.entered.gross') }))).toBeTruthy()
    await save(user)

    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    const [patch] = backend.callsTo(new RegExp(`${P}/articles/article-1$`), 'PATCH')
    expect(patch.body).toMatchObject({ prices: [{ locationId: 'location-1', listPrice: '14.90', listPriceEntered: 'net' }] })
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

  // KAN-1797: a unit without decimals dropped the point: «0.5» became 5.
  it.each(['minimum', 'target', 'purchaseUnitContent'] as const)('«0.5» in %s stands as typed; for pieces it is refused, for litres it is sent', async (key) => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.type(field(t('parts.dialog.number')), 'OL-1')
    await user.type(field(t('parts.dialog.name')), 'Motoröl')
    await user.click(field(t('parts.dialog.kind')))
    await user.click(await screen.findByRole('option', { name: t('parts.article.kind.stock') }))
    await chooseUnit(user, 'Stück')
    await user.type(field(t('parts.dialog.storagePlace')), 'A-1')
    const quantity = field(t(`parts.dialog.${key}`))
    expect(await keyByKey(user, quantity, '0.5')).toEqual(['0', '0.', '0.5'])
    await save(user)
    expect(await screen.findByText('Nur ganze Zahlen')).toBeInTheDocument()
    expect(quantity).toHaveValue('0.5')
    // A lone «-» is no figure either, and is not sent as none.
    await keyByKey(user, quantity, '-')
    await save(user)
    expect(await screen.findByText('Noch keine gültige Zahl')).toBeInTheDocument()
    expect(writes(backend)).toHaveLength(0)

    await keyByKey(user, quantity, '0.5')
    await chooseUnit(user, 'Liter')
    await save(user)
    await waitFor(() => expect(writes(backend)).toHaveLength(1))
    const body = writes(backend)[0].body as { purchaseUnitContent: string | null; locations: Record<string, string | null>[] }
    expect(key === 'purchaseUnitContent' ? body[key] : body.locations[0][key]).toBe('0.5')
  })

  it('a fraction typed before the unit was chosen is refused once the unit takes whole numbers only', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.type(field(t('parts.dialog.number')), 'OL-1')
    await user.type(field(t('parts.dialog.name')), 'Motoröl')
    await keyByKey(user, field(t('parts.dialog.purchaseUnitContent')), '0.5')
    await chooseUnit(user, 'Stück')
    await save(user)
    expect(await screen.findByText('Nur ganze Zahlen')).toBeInTheDocument()
    expect(writes(backend)).toHaveLength(0)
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
    // Only the field changed: «keep on the shelf» leaves a field not named as it is.
    expect(put.body).toEqual({ locations: [{ locationId: 'location-1', storagePlace: 'R1' }] })
  })

  it('a save with nothing changed says so and sends nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog(article())
    await screen.findByDisplayValue('Öllager')
    // Stored «200.000» shows as a person writes it; the purchase price 8.4250 to the Rappen, as T3 rounds it.
    expect(screen.getByDisplayValue('200')).toBeTruthy()
    expect(screen.getByDisplayValue('CHF 8.43')).toBeTruthy()
    await save(user)
    expect(await screen.findByText(t('common.noChanges'))).toBeTruthy()
    expect(writes(backend)).toHaveLength(0)
  })

  it('the supplier of the number and the preferred supplier at the location are two fields (review probes A and B)', async () => {
    const user = userEvent.setup()
    const backend = install()
    const shelf = location().shelf!
    // A: no preferred supplier at the location. B: another one than the number's.
    for (const preferred of [null, { preferredSupplierContactId: 'contact-8', preferredSupplierName: 'Zweite Teile GmbH' }]) {
      const read = article({ locations: [location({ shelf: { ...shelf, preferredSupplierContactId: null, preferredSupplierName: null, ...preferred } })] })
      const { unmount } = renderWithProviders(<ArticleDialog opened onClose={() => {}} onSaved={() => {}} article={read} />)
      await screen.findByDisplayValue('Öllager')
      expect(screen.getByDisplayValue('BA-20100')).toBeTruthy()
      expect((field(t('parts.dialog.supplier')) as HTMLInputElement).value).toBe('Beispiel Autoteile AG')
      expect((field(t('parts.dialog.preferredSupplier')) as HTMLInputElement).value).toBe(preferred ? 'Zweite Teile GmbH' : '')
      await save(user)
      expect(await screen.findByText(t('common.noChanges'))).toBeTruthy()
      unmount()
    }
    expect(writes(backend)).toHaveLength(0)
  })

  it('the article saved and its shelf refused: said so, and the next save sends the shelf only, with the new version (probe C)', async () => {
    const user = userEvent.setup()
    let refuse = true
    const backend = install({
      put: () =>
        refuse
          ? status(409, { error: { code: 'conflict', message: 'stale', details: { reason: 'version_mismatch' } } })
          : article({ name: 'Neu', version: 5 }),
    })
    const { onSaved } = renderDialog(article())
    const name = await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    await user.clear(name)
    await user.type(name, 'Neu')
    const place = screen.getByDisplayValue('Öllager')
    await user.clear(place)
    await user.type(place, 'R1')
    await save(user)
    expect(await screen.findByText(new RegExp(t('parts.dialog.shelfNotSaved')))).toBeTruthy()
    expect(onSaved).not.toHaveBeenCalled()
    refuse = false
    await save(user)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(new RegExp(`${P}/articles/article-1$`), 'PATCH')).toHaveLength(1)
    const puts = backend.callsTo(new RegExp(`${P}/articles/article-1/stock-keeping$`), 'PUT')
    expect(puts.map((call) => call.headers.get('If-Match'))).toEqual(['4', '4'])
    expect(puts[1].body).toEqual({ locations: [{ locationId: 'location-1', storagePlace: 'R1' }] })
  })

  it('closed after the article was saved and its shelf refused, the page learns the article as stored', async () => {
    const user = userEvent.setup()
    install({ put: () => status(409, { error: { code: 'conflict', message: 'stale', details: { reason: 'version_mismatch' } } }) })
    const { onSaved, onClose } = renderDialog(article())
    const name = await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    await user.clear(name)
    await user.type(name, 'Neu')
    const place = screen.getByDisplayValue('Öllager')
    await user.clear(place)
    await user.type(place, 'R1')
    await save(user)
    await screen.findByText(new RegExp(t('parts.dialog.shelfNotSaved')))
    await user.click(screen.getByRole('button', { name: t('common.cancel') }))
    expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ name: 'Neu', version: 4 }))
    expect(onClose).not.toHaveBeenCalled()
  })

  it('a stock article where it is not kept shows no shelf to fill and saves its own fields (probe D)', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog(article({ locations: [location({ shelf: null })] }))
    expect(await screen.findByText(t('parts.dialog.notKeptHere'))).toBeTruthy()
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(t('parts.dialog.storagePlace')) })).toBeNull()
    const name = screen.getByDisplayValue('Motoröl 5W-30 Longlife')
    await user.clear(name)
    await user.type(name, 'Neu')
    await save(user)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(writes(backend).map((call) => call.method)).toEqual(['PATCH'])
  })

  it('check 153: a reader without «see purchase prices» is offered no purchase price', async () => {
    install()
    renderDialog(article({ locations: [location({ purchase: null, salesPrice: null })] }))
    await screen.findByDisplayValue('Öllager')
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(t('parts.dialog.purchasePrice')) })).toBeNull()
    expect(screen.queryByText(/CHF 8\.4/)).toBeNull()
    // No «no price» either: a proposal worked out from the purchase price is not theirs to see.
    expect(screen.queryByText(new RegExp(t('parts.article.prices.noSalesPrice')))).toBeNull()
  })

  it('without a sales price says «Kein Preis: …» once, not «Verkaufspreis: Kein Preis: …» (KAN-1077)', async () => {
    install()
    renderDialog(article({ locations: [location({ salesPrice: null })] }))
    expect(await screen.findByText(t('parts.article.prices.noSalesPrice'))).toBeTruthy()
    expect(screen.queryByText(new RegExp(`${t('parts.article.prices.sales')}: ${t('parts.article.prices.noSalesPrice')}`))).toBeNull()
  })

  it('shows the sales price a new line proposes, and says how it is worked out once a price is typed', async () => {
    const user = userEvent.setup()
    install()
    renderDialog(article())
    // As the T4 design draws it: the amount, the price it comes from and that price's date.
    expect(await screen.findByText('Verkaufspreis: CHF 14.90 inkl. MWST, Listenpreis vom 01.12.2026.')).toBeTruthy()
    // The side a price is typed on is read for the location once that is known (KAN-914).
    const manual = await waitFor(() => field(t('parts.dialog.manualPrice', { entered: t('parts.article.prices.entered.gross') })))
    await user.type(manual, '20')
    expect(screen.getByText(t('parts.dialog.salesPriceAfterSave'))).toBeTruthy()
  })

  it('a supplier without his article number is said beside the field, nothing sent', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderDialog(article({ kind: 'without_stock', locations: [], supplierNumbers: [] }))
    await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    await user.click(field(t('parts.dialog.supplier')))
    await user.click(await screen.findByRole('option', { name: 'Beispiel Autoteile AG' }))
    await save(user)
    expect(screen.getByText(t('parts.dialog.required'))).toBeTruthy()
    expect(writes(backend)).toHaveLength(0)
  })

  it('a field of text is compared as text: «3.10» to «3.1» and «12.50» to «12.5» are changes (re-review N1)', async () => {
    const user = userEvent.setup()
    const backend = install()
    const { onSaved } = renderDialog(article({ number: '12.50', locations: [location({ shelf: { ...location().shelf!, storagePlace: '3.10' } })] }))
    const place = await screen.findByDisplayValue('3.10')
    await user.clear(place)
    await user.type(place, '3.1')
    const number = screen.getByDisplayValue('12.50')
    await user.clear(number)
    await user.type(number, '12.5')
    await save(user)
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(backend.callsTo(new RegExp(`${P}/articles/article-1$`), 'PATCH')[0].body).toEqual({ confirmDouble: false, number: '12.5' })
    expect(backend.callsTo(new RegExp(`${P}/articles/article-1/stock-keeping$`), 'PUT')[0].body).toEqual({
      locations: [{ locationId: 'location-1', storagePlace: '3.1' }],
    })
  })

  it('another location chosen, what was said about the one left is gone (re-review N3)', async () => {
    const user = userEvent.setup()
    install({
      locations: [
        { id: 'location-1', name: 'Hauptsitz' },
        { id: 'location-2', name: 'Filiale' },
      ],
      put: () => status(409, { error: { code: 'conflict', message: 'stale', details: { reason: 'version_mismatch' } } }),
    })
    renderDialog(article())
    const name = await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    await user.clear(name)
    await user.type(name, 'Neu')
    const place = screen.getByDisplayValue('Öllager')
    await user.clear(place)
    await user.type(place, 'R1')
    await save(user)
    await screen.findByText(new RegExp(t('parts.dialog.shelfNotSaved')))
    await user.click(field(t('parts.dialog.location')))
    await user.click(await screen.findByRole('option', { name: 'Filiale' }))
    expect(screen.queryByText(new RegExp(t('parts.dialog.shelfNotSaved')))).toBeNull()
  })

  it('a Betrieb without an active location: no prices or shelf to fill, no stock article, said so (re-review N4)', async () => {
    const user = userEvent.setup()
    install({ locations: [] })
    renderDialog()
    expect(await screen.findByText(t('parts.dialog.noLocation'))).toBeTruthy()
    expect(screen.queryByRole('textbox', { name: (n) => n.startsWith(t('parts.dialog.purchasePrice')) })).toBeNull()
    await user.click(field(t('parts.dialog.kind')))
    expect(screen.queryByRole('option', { name: t('parts.article.kind.stock') })).toBeNull()
  })

  it('another location chosen, «Keine Änderungen» said about the one left is gone too', async () => {
    const user = userEvent.setup()
    install({ locations: [{ id: 'location-1', name: 'Hauptsitz' }, { id: 'location-2', name: 'Filiale' }] })
    renderDialog(article())
    await screen.findByDisplayValue('Öllager')
    await save(user)
    expect(await screen.findByText(t('common.noChanges'))).toBeTruthy()
    await user.click(field(t('parts.dialog.location')))
    await user.click(await screen.findByRole('option', { name: 'Filiale' }))
    expect(screen.queryByText(t('common.noChanges'))).toBeNull()
  })

  it('the locations could not be read: said as such, and a new stock article is refused beside «Art», nothing sent', async () => {
    const user = userEvent.setup()
    const backend = install({ locations: () => status(500, { error: { code: 'internal', message: 'down' } }) })
    renderDialog()
    expect(await screen.findByText(t('parts.dialog.locationsError'))).toBeTruthy()
    expect(screen.queryByText(t('parts.dialog.noLocation'))).toBeNull()
    await waitFor(() => expect((field(t('parts.dialog.articleGroup')) as HTMLInputElement).value).toBe('Ersatzteile'))
    await user.type(field(t('parts.dialog.number')), 'OL-1')
    await user.type(field(t('parts.dialog.name')), 'Öl')
    await chooseUnit(user, 'Liter')
    await user.click(field(t('parts.dialog.kind')))
    await user.click(await screen.findByRole('option', { name: t('parts.article.kind.stock') }))
    await save(user)
    // In the price part and beside «Art».
    expect(screen.getAllByText(t('parts.dialog.locationsError'))).toHaveLength(2)
    expect(writes(backend)).toHaveLength(0)
  })

  it('a stock article in a Betrieb without a location says so once', async () => {
    install({ locations: [] })
    renderDialog(article())
    await screen.findByDisplayValue('Motoröl 5W-30 Longlife')
    expect(await screen.findAllByText(t('parts.dialog.noLocation'))).toHaveLength(1)
  })
})
