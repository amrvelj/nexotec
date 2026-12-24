// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from './index'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../test/fakeBackend'
import type { StockItemPage, StockItemRead } from '../api/types'
import { ContactPointsEditor } from '../modules/contact/components/contact-detail/ContactPointsEditor'
import { ContactCreateFlow } from '../modules/contact/components/ContactCreateFlow'
import { SalesDocumentsSection } from '../modules/sales/components/SalesDocumentsSection'
import { ValuationCreateDialog } from '../modules/valuation/components/ValuationCreateDialog'
import { DetailsTab } from '../modules/stock/components/stock-detail/DetailsTab'
import { DmsShell } from '../layout/DmsShell'
import { UsersListPage } from '../pages/UsersListPage'
import { StockListPage } from '../modules/stock/pages/StockListPage'

// KAN-364 — four kit components merged English defaults under optional
// labels, and no screen passed the views-and-filters panel any: every list
// showed "Views", "Manage filters", "+ New filter…", "Save" and "Cancel" in
// every UI language, and the filter and view row actions and the overlay's
// close button were English names no caller could change. The labels are
// required now and every caller passes translated keys. The Filter Builder's
// condition names and a saved filter's text (KAN-415), the save-view confirm
// button's name (KAN-416) and the Action Bar's controls (KAN-364 part 2) are
// keys too.
//
// Hardcoded French expectations, not i18n.t(): a key missing from both sides
// must fail here.

// jsdom has no layout, so TanStack Virtual would window down to zero rows.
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

afterEach(async () => {
  window.localStorage.clear()
  await i18n.changeLanguage('de')
})

// KAN-422 adds the rest of the kit's former defaults: DataGrid's, Wizard's,
// GlobalSearch's, Picker's, InlineEditField's and DocumentPreview's.
const ENGLISH = /^(\+ New filter…|New filter…|Views|Manage filters|Save current view as…|Reset|Delete view|Edit filter|Duplicate filter|Delete filter|Save|Cancel|Close|Primary|No longer valid|Does not work|Consent|Save view|contains|is exactly|is not|is|equals|greater than|less than|at least|at most|is today|is this week|is this month|is this year|is in the last N days|is more than N days ago|.* (contains|is exactly|is not|is|equals|at least|at most) .*|Not .*|Refresh|Change row density|Showing .*|Loading…|Retry|Row actions|Select all|Select row|Next|Submit|Back|Recent|No matches|Search failed — try again\.|Not set|Download)$/
function englishOnScreen(): string[] {
  const found: string[] = []
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent?.trim() ?? ''
    if (ENGLISH.test(text)) found.push(text)
  }
  document.body.querySelectorAll('[aria-label], [placeholder]').forEach((el) => {
    for (const value of [el.getAttribute('aria-label'), el.getAttribute('placeholder')]) {
      if (value && ENGLISH.test(value)) found.push(value)
    }
  })
  return found
}

const NOW = '2026-10-01T09:00:00Z'
const STOCK_PAGE = {
  items: [{
    id: 's1', stockNumber: 'ST-3640', vehicleLabel: 'VW Golf GTI', vin: 'WVWZZZ1KZ00000001', vehicleId: null,
    condition: 'used', conditionChangeTargets: [], lifecycleStatus: 'in_stock', reservationState: 'none', ageingBucket: 'green',
    odometerKm: 12500, listPrice: '42500.00', effectivePrice: '42500.00', basePrice: null, bodyStyle: null,
    exteriorColour: null, firstRegistrationDate: '2021-04-01', inStockAt: NOW, leftStockAt: null, isInvoiceable: true,
    locationId: null, notionalInputTaxAmount: null, notionalInputTaxApplicable: null,
    notionalInputTaxOverridden: false, notionalInputTaxRate: null, orderDate: null, expectedDelivery: null,
    pipelineRef: null, purchaseDate: null, purchaseInvoiceRef: null, purchasePrice: null,
    supplierIsVatRegistered: null, supplierContactId: null, supplierLabel: null, valuationRefAmount: null, valuationRefId: null,
    valuationRefSource: null, valuationRefValuedAt: null, createdAt: NOW, updatedAt: NOW, version: 1,
  }],
  nextCursor: null, total: 1, totalIsEstimate: false,
} as unknown as StockItemPage

// The users list, which keeps the old views-and-filters panel and action bar until its UIR-04 PR (KAN-1207).
const ADMIN_USERS = {
  items: [{
    id: 'u-1', firstName: 'Anna', lastName: 'Meier', email: 'anna@example.ch', phone: null, directDial: null, jobTitle: null,
    department: null, employeeNumber: null, lineManagerId: null, lineManagerName: null, otherDealershipNames: [],
    role: null, accessRoles: ['sales'], isDealerManager: true, status: 'active', validFrom: null, validTo: null,
    invitedAt: '2026-01-01T00:00:00Z', lastLoginAt: '2026-10-18T08:30:00Z', deactivatedAt: null, deactivationReason: null,
    hasSignatureImage: false, correspondenceLanguage: null, signatureBlock: null, invitationExpiresAt: null,
    primaryLocationId: null, additionalLocationIds: [], version: 1,
  }],
  nextCursor: null,
}

describe('kit components speak the UI language on the app\'s screens (KAN-364)', () => {
  it('French UI: the Stock list\'s toolbar line, «Filtre» and its filter editor show their labels in French (KAN-1205)', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => STOCK_PAGE }])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('ST-3640')

    // The standard views as tabs, and refresh.
    expect(screen.getByRole('group', { name: 'Vues' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Tous/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Longtemps en stock/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Actualiser' })).toBeInTheDocument()

    // «Filtre»: the fields, then the one filter editor on the stock status.
    await user.click(screen.getByRole('button', { name: 'Filtre' }))
    expect(await screen.findByText('Filtrer par')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Statut de stock/ }))
    expect(await screen.findByRole('button', { name: /Tous les champs/ })).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: /^Pipeline/ }))
    // KAN-415: the chip is French text, not "… is Pipeline".
    expect(await screen.findByRole('button', { name: 'Retirer le filtre : Statut de stock' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tout retirer' })).toBeInTheDocument()

    // «Affichage»: the key figures' switch, the row height, the columns.
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'Affichage' }))
    expect(await screen.findByRole('switch', { name: /Chiffres clés/ })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Hauteur des lignes' })).toBeInTheDocument()

    expect(englishOnScreen()).toEqual([])
  })

  // KAN-1205/KAN-1207: on the users list, which keeps the old views-and-filters control until its UIR-04
  // PR (the stock, contact, Sales, valuations, workshop, parts and vehicle lists are on the toolbar line).
  it('French UI: the users list\'s views-and-filters panel and its filter builder show their labels in French', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /\/dealerships\/dealership-1\/users$/, handler: () => ADMIN_USERS },
      { method: 'GET', match: /\/dealerships\/dealership-1\/locations$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(<UsersListPage />, { route: '/administration/users' })
    await screen.findByText('anna@example.ch')

    await user.click(screen.getByRole('button', { name: /Tous les utilisateurs/ }))
    expect(await screen.findByText('Vues')).toBeInTheDocument()
    expect(screen.getByText('Gérer les filtres')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Enregistrer la vue actuelle sous…' })).toBeInTheDocument()

    expect(screen.getByRole('button', { name: 'Actualiser' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Modifier la densité des lignes' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Enregistrer la vue actuelle sous…' }))
    expect(screen.getByRole('button', { name: 'Enregistrer la vue' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Nouveau filtre…' }))
    await user.selectOptions(screen.getAllByRole('combobox')[0], 'status')
    expect(screen.getByRole('button', { name: 'Enregistrer' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Annuler' })).toBeInTheDocument()
    expect(screen.getAllByRole('option', { name: 'est' }).length).toBeGreaterThan(0)
    // KAN-476: «n'est pas», where the endpoint applies it, is named in French.
    expect(screen.getAllByRole('option', { name: "n'est pas" }).length).toBeGreaterThan(0)
    await user.click(screen.getByRole('button', { name: 'Enregistrer' }))
    expect(await screen.findByRole('button', { name: 'Modifier le filtre' })).toBeInTheDocument()
    // KAN-415: the saved filter is French text, not "… is …".
    expect(screen.getByText(/^Statut : /)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Supprimer le filtre' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Réinitialiser' })).toBeInTheDocument()

    expect(englishOnScreen()).toEqual([])
  })

  it('French UI: a contact\'s phone rows, their menu and the add row are French', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([])
    const label = i18n.t('contactDetail.contactPoints.phoneNumbers')
    renderWithProviders(
      <ContactPointsEditor<'mobile'>
        label={label}
        valueLabel={i18n.t('contactDetail.contactPoints.phoneValueColumn')}
        addLabel={i18n.t('contactDetail.contactPoints.addPhone')}
        typeOptions={[{ value: 'mobile', label: 'Mobile' }]}
        rows={[{ id: 'p1', type: 'mobile', value: '+41791112233', isPrimary: true, consentGranted: false }]}
        newRowType="mobile"
        renderValueEditor={(value) => <span>{value}</span>}
        onCreate={async () => {}}
        onUpdate={async () => {}}
        onDelete={async () => {}}
      />,
    )

    expect(screen.getByText('Consentement')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: `Actions de la ligne ${label}` }))
    expect(await screen.findByText("N'est plus valable")).toBeInTheDocument()
    expect(screen.getByText('Ne fonctionne pas')).toBeInTheDocument()
    expect(englishOnScreen()).toEqual([])
  })

  it('French UI: the overlay DmsShell mounts names its close button in French', async () => {
    const user = userEvent.setup()
    // KAN-438: fr loads on demand; load the bundle the expected name is read from.
    await i18n.loadLanguages('fr')
    installFakeBackend([
      {
        method: 'GET',
        match: /\/me\/preferences\/ui$/,
        handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'fr', density: 'default' } }),
      },
      {
        method: 'GET',
        match: /\/auth\/me$/,
        handler: () => ({
          user: {
            id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
            phone: null, role: 'service_advisor', accessRoles: ['sales'], isDealerManager: false,
            employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
            createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
          },
          activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
          memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }], entitlements: ALL_ENTITLEMENTS,
        }),
      },
    ])
    function OpenContact() {
      const overlay = useOverlay()
      return (
        <button type="button" onClick={() => overlay.push({ key: 'c1', content: <p>Fiche contact</p> })}>
          ouvrir
        </button>
      )
    }
    renderWithProviders(
      <DmsShell>
        <OpenContact />
      </DmsShell>,
    )
    await screen.findByRole('navigation', { name: i18n.getFixedT('fr')('shell.sidebar.mainNavigation') })

    await user.click(screen.getByRole('button', { name: 'ouvrir' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Fiche contact')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Fermer' }))
    expect(screen.queryByText('Fiche contact')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Close' })).toBeNull()
  })
})

const SHELL_ROUTES = [
  {
    method: 'GET',
    match: /\/me\/preferences\/ui$/,
    handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'fr', density: 'default' } }),
  },
  {
    method: 'GET',
    match: /\/auth\/me$/,
    handler: () => ({
      user: {
        id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
        phone: null, role: 'service_advisor', accessRoles: ['sales'], isDealerManager: false,
        employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
        createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
      },
      activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
      memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }], entitlements: ALL_ENTITLEMENTS,
    }),
  },
]

// KAN-422 — the rest of the kit took required labels. Several screens had
// shown the English default: the valuation's contact picker («No matches»),
// the document preview's hardcoded «Loading…». Each screen below renders the
// component's labels in French, and nothing English is left. (PresentMode has
// no app screen yet; the kit's own test covers it.)
describe('the rest of the kit speaks the UI language on the app\'s screens (KAN-422)', () => {
  it('DataGrid: the Stock list\'s footer count and row menu are French', async () => {
    await i18n.changeLanguage('fr')
    installFakeBackend([{ match: /^\/inventory\/stock-items$/, handler: () => STOCK_PAGE }])
    renderWithProviders(<StockListPage />, { route: '/stock' })
    await screen.findByText('ST-3640')

    // KAN-1205: the footer names the sort after the count.
    expect(screen.getByText(/^1 sur 1 affiché\(s\), trié par Jours en stock ▼/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Actions de la ligne' })).toBeInTheDocument()
    expect(englishOnScreen()).toEqual([])
  })

  it('Wizard: the contact create flow\'s footer buttons are French', async () => {
    await i18n.changeLanguage('fr')
    installFakeBackend([{ match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) }])
    renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)

    // One page (KAN-1308): the footer holds cancel and submit, no «Suivant» / «Précédent».
    expect(await screen.findByRole('button', { name: 'Créer le contact' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Annuler' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Suivant' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Précédent' })).toBeNull()
    expect(englishOnScreen()).toEqual([])
  })

  it('GlobalSearch: the shell\'s search, its empty line and its failure line are French', async () => {
    const user = userEvent.setup()
    let failSearch = false
    installFakeBackend([
      ...SHELL_ROUTES,
      { method: 'GET', match: /\/contacts$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'GET',
        match: /\/vehicle-mdm\/search$/,
        handler: () =>
          failSearch
            ? { __status: 503, body: { error: { code: 'unavailable', message: 'down', details: null } } }
            : { resolved: null, pickerCandidates: [], filtered: { items: [], nextCursor: null, total: 0, totalIsEstimate: false } },
      },
    ])
    renderWithProviders(<DmsShell><div /></DmsShell>)

    await user.click(await screen.findByRole('button', { name: 'Rechercher…' }))
    await user.type(screen.getByRole('combobox'), 'zzz')
    expect(await screen.findByText('Aucun résultat', {}, { timeout: 2000 })).toBeInTheDocument()
    failSearch = true
    await user.type(screen.getByRole('combobox'), 'y')
    expect(
      await screen.findByText('La recherche a échoué — veuillez réessayer.', {}, { timeout: 2000 }),
    ).toBeInTheDocument()
    expect(englishOnScreen()).toEqual([])
  })

  it('Picker: the valuation\'s contact picker says «no matches» in French', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/integrations\/capabilities\/valuation$/, handler: () => ({ capabilityCode: 'valuation', granted: true }) },
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} />)

    await user.click(await screen.findByRole('button', { name: 'Rechercher un contact' }))
    const picker = await screen.findByRole('dialog', { name: 'Rechercher un contact' })
    await user.type(within(picker).getByRole('textbox'), 'zzz')

    expect(await within(picker).findByText('Aucun résultat', {}, { timeout: 2000 })).toBeInTheDocument()
    expect(englishOnScreen()).toEqual([])
  })

  it('InlineEditField: an empty stock figure offers «Saisir le kilométrage», other empties read «Non renseigné» (KAN-923)', async () => {
    await i18n.changeLanguage('fr')
    installFakeBackend([])
    const item = { ...STOCK_PAGE.items[0], odometerKm: null } as unknown as StockItemRead
    renderWithProviders(
      <DetailsTab item={item} locale="fr-CH" onSaveField={vi.fn()} onReload={vi.fn()} onRecordPurchase={vi.fn()} />,
    )

    expect(screen.getByText('Saisir le kilométrage')).toBeInTheDocument()
    expect(screen.getAllByText('Non renseigné').length).toBeGreaterThan(0)
    expect(englishOnScreen()).toEqual([])
  })

  it('DocumentPreview: the contract document\'s loading line and download button are French', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: () => ({
          items: [{ id: 'd1', version: 1, correspondenceLanguage: 'fr', renderedAt: '2026-10-28T08:00:00Z' }],
          nextCursor: null,
        }),
      },
      // The PDF stays in flight, so the preview shows its loading line.
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => new Promise(() => {}) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" />)

    await user.click(await screen.findByText('Version 1'))

    expect(await screen.findByText('Chargement…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Télécharger' })).toBeInTheDocument()
    expect(englishOnScreen()).toEqual([])
  })
})
