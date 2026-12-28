// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState, type ReactElement } from 'react'
import { Route, Routes, useLocation } from 'react-router-dom'
import i18n from '../i18n'
import { createQueryClient } from '../api/queryClient'
import { useAuth } from '../auth/AuthContext'
import { DataExportPage } from '../modules/admin/pages/DataExportPage'
import { LetterheadPage } from '../modules/admin/pages/LetterheadPage'
import { OnboardingPage } from '../modules/admin/pages/OnboardingPage'
import { PublishingPage } from '../modules/admin/pages/PublishingPage'
import { WithoutOrderListPage } from '../modules/parts/pages/WithoutOrderListPage'
import { SalesListPage } from '../modules/sales/pages/SalesListPage'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, ALL_READABLE_MODULES, installFakeBackend, status, type FakeBackend, type FakeRoute } from '../test/fakeBackend'
import { renderWithProviders } from '../test/renderWithProviders'
import { DmsShell } from './DmsShell'

// KAN-1655: after a switch of the Betrieb the open page stays, but nothing it held of the Betrieb before does: a notice,
// a chosen location, ticked rows. The shell mounts the page anew once the loaded answers are emptied (KAN-1613), so
// this holds for every page; the five where it was seen are walked here with the real shell and the real pages. What
// was typed is thrown away with it, so the switch asks first, as a way out does (ADR-401) — and only then.

// jsdom has no layout: render every row.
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

type Betrieb = 'nord' | 'sued'
const NAME = { nord: 'Garage Nord AG', sued: 'Garage Süd AG' }
const BETRIEBE = [{ id: 'nord', legalName: NAME.nord, status: 'active' }, { id: 'sued', legalName: NAME.sued, status: 'active' }]
const NOW = '2026-12-01T09:00:00Z'
const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const user = userEvent.setup()

const JSDOM_WIDTH = window.innerWidth
const { createObjectURL, revokeObjectURL } = URL
beforeEach(() => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  URL.createObjectURL = vi.fn(() => 'blob:fake')
  URL.revokeObjectURL = vi.fn()
})
afterEach(() => {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: JSDOM_WIDTH })
  URL.createObjectURL = createObjectURL
  URL.revokeObjectURL = revokeObjectURL
  window.localStorage.clear()
})

/** The API of one session: a read answers for the Betrieb in its path, a list of the active one. */
function install(routes: (active: () => Betrieb) => FakeRoute[], refuseSwitch = false): FakeBackend {
  let active: Betrieb = 'nord'
  const session = () => ({
    user: {
      id: 'user-1', dealershipId: 'nord', firstName: 'Anna', lastName: 'Chef', email: 'anna@example.ch', phone: null, role: 'gm',
      accessRoles: ['sales'], isDealerManager: true, employmentStatus: 'active', authIdentityId: 'a', status: 'active', version: 1,
      createdAt: NOW, updatedAt: NOW, hasPhoto: false,
    },
    activeDealership: BETRIEBE.find((each) => each.id === active),
    memberships: BETRIEBE,
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
    readableModules: ALL_READABLE_MODULES,
    isActiveDealershipManager: true,
  })
  return installFakeBackend([
    ...routes(() => active),
    { method: 'GET', match: /^\/auth\/me$/, handler: session },
    {
      method: 'POST',
      match: /^\/auth\/switch-dealership$/,
      handler: ({ body }) => {
        if (refuseSwitch) return status(403, { error: { code: 'forbidden', message: 'x', details: null } })
        active = (body as { dealershipId: Betrieb }).dealershipId
        return session()
      },
    },
    { method: 'GET', match: /^\/dealerships\/[^/]+\/status$/, handler: () => ({ dealershipId: active, state: 'ok', attentionCount: 0, items: [] }) },
  ])
}

const of = (pathname: string) => pathname.split('/')[2] as Betrieb

/** Draws the page in the shell; resolves once the user is known, for the page is drawn without the shell before. */
async function open(route: string, page: ReactElement) {
  renderWithProviders(
    <DmsShell>
      <Session />
      <Routes>
        <Route path={route} element={page} />
        <Route path="*" element={<p>another page</p>} />
      </Routes>
    </DmsShell>,
    { route, queryClient: createQueryClient() },
  )
  await screen.findByRole('button', { name: t('shell.sidebar.accountMenu') })
}

function Session() {
  const { activeDealership } = useAuth()
  return <output aria-label="session">{`${activeDealership?.id} ${useLocation().pathname}`}</output>
}

const session = () => screen.getByRole('status', { name: 'session' })
const switcher = () => screen.getByRole('button', { name: t('shell.sidebar.accountMenu') })
async function switchTo(betrieb: Betrieb) {
  await user.click(switcher())
  await user.click(await screen.findByRole('menuitem', { name: NAME[betrieb] }))
}
const switchedTo = (betrieb: Betrieb) => waitFor(() => expect(session()).toHaveTextContent(new RegExp(`^${betrieb} `)))

const location = (betrieb: Betrieb) => ({
  id: `loc-${betrieb}`, dealershipId: betrieb, name: `Filiale ${betrieb}`, code: 'FIL', isActive: true, letterheadAddressOverride: null,
})

const letterhead = (): FakeRoute[] => [
  {
    method: 'GET',
    match: /^\/dealerships\/[^/]+\/document-template$/,
    handler: ({ pathname }) => ({
      id: `template-${of(pathname)}`, dealershipId: of(pathname), headerNoteDe: null, headerNoteFr: null, headerNoteIt: null, headerNoteEn: null,
      headerLayout: 'logo_left', logoSize: 'm', addressWindow: 'right', footerColumns: ['company'], draftWatermark: true, pageNumbers: true,
      version: 4, createdAt: NOW, updatedAt: NOW,
    }),
  },
  { method: 'GET', match: /^\/dealerships\/[^/]+\/locations$/, handler: ({ pathname }) => ({ items: [location(of(pathname))] }) },
  {
    method: 'GET',
    match: /^\/dealerships\/[^/]+\/branding$/,
    handler: ({ pathname }) => ({
      dealershipId: of(pathname), primaryColor: '#7C3AED', secondaryColor: null, assets: [], locationLogos: [], version: 7,
      placements: { documentHeader: true, priceTag: true, listing: true, emailSignature: true, appHeader: false },
      contrast: { minimumRatio: 4.5, passes: true, pairs: [] },
    }),
  },
  {
    method: 'GET',
    match: /\/document-template\/preview$/,
    handler: () => new Response(new Uint8Array([0x25, 0x50, 0x44, 0x46]), { headers: { 'content-type': 'application/pdf' } }),
  },
]

const publishing = (): FakeRoute[] => [
  {
    method: 'GET',
    match: /^\/dealerships\/[^/]+\/publishing-profile$/,
    handler: ({ pathname }) => ({
      dealershipId: of(pathname), tradeName: NAME[of(pathname)], website: null, websiteDomain: null, isPublished: false, socialProfiles: {},
      shortDescription: {}, longDescription: {}, impressum: {}, privacyNotice: {}, withdrawalWording: {}, agbUrl: null, agbDocument: null,
      warrantyText: {}, mfkStatement: {}, priceDisplayWording: {}, standardEquipmentBlurb: {}, tradeInPromotionText: {}, deliveryFeeChf: null,
      financingTermMonths: null, financingDownPaymentChf: null, financingResidualValueChf: null, financingNominalRatePct: null,
      financingEffectiveRatePct: null, financingProvider: null, locationOverrides: [], images: [], version: 4, updatedAt: NOW,
      leadRouting: [{
        locationId: `loc-${of(pathname)}`, locationName: `Filiale ${of(pathname)}`, leadEmail: null, leadPhone: null, createsTask: false,
        recipientUserId: null, recipientRole: null,
      }],
    }),
  },
  { method: 'GET', match: /\/publishing-profile\/validation$/, handler: () => ({ channel: 'website', ready: true, missing: [] }) },
  { method: 'GET', match: /\/public-stock$/, handler: ({ pathname }) => ({ dealershipId: of(pathname), total: 0, items: [] }) },
]

interface Case {
  route: string
  page: ReactElement
  routes: (active: () => Betrieb) => FakeRoute[]
  /** Chooses in the first Betrieb what must not outlive it, and sees it stand there. */
  choose: () => Promise<void>
  /** The page of the second Betrieb has loaded. */
  loaded: () => Promise<unknown>
  /** What was chosen is gone. */
  gone: (backend: FakeBackend) => void
}

const PAGES: [string, Case][] = [
  ['Datenexport: the notice of a requested export', {
    route: '/administration/advanced/export',
    page: <DataExportPage />,
    routes: () => [
      { method: 'POST', match: /^\/dealerships\/nord\/exports$/, handler: () => status(202, { id: 'e-1', dealershipId: 'nord', status: 'requested', version: 1 }) },
      { method: 'GET', match: /^\/dealerships\/[^/]+\/exports$/, handler: () => ({ items: [], nextCursor: null }) },
    ],
    choose: async () => {
      await user.click(await screen.findByRole('button', { name: t('dataExport.request') }))
      await screen.findByText(t('dataExport.requested'))
    },
    loaded: () => screen.findByRole('button', { name: t('dataExport.request') }),
    gone: () => expect(screen.queryByText(t('dataExport.requested'))).toBeNull(),
  }],
  ['Veröffentlichung: the chosen location', {
    route: '/administration/sales/publishing',
    page: <PublishingPage />,
    routes: publishing,
    choose: async () => {
      await user.click(await screen.findByRole('textbox', { name: t('publishing.scope.label') }))
      await user.click(await screen.findByRole('option', { name: 'Filiale nord' }))
      await screen.findByText(t('publishing.scope.inherits'))
    },
    loaded: () => screen.findByText(`Öffentlicher Name: ${NAME.sued}`),
    gone: () => {
      expect(screen.getByRole('textbox', { name: t('publishing.scope.label') })).toHaveValue(t('publishing.scope.betrieb'))
      expect(screen.getByRole('heading', { name: 'Rechtliche Angaben' })).toBeInTheDocument()
    },
  }],
  ['Briefkopf: the chosen location', {
    route: '/administration/advanced/letterhead',
    page: <LetterheadPage />,
    routes: letterhead,
    choose: async () => {
      await user.click(await screen.findByRole('textbox', { name: t('letterhead.preview.location') }))
      await user.click(await screen.findByRole('option', { name: /Filiale nord/ }))
      await screen.findByRole('heading', { name: `${t('letterhead.location.title')} · Filiale nord` })
    },
    loaded: () => screen.findByRole('textbox', { name: t('letterhead.preview.location') }),
    gone: (backend) => {
      expect(screen.getByRole('heading', { name: t('letterhead.location.title') })).toBeInTheDocument()
      const asked = backend.callsTo(/^\/dealerships\/sued\/document-template\/preview$/)
      expect(asked.length).toBeGreaterThan(0)
      expect(asked.filter((call) => call.path.includes('loc-nord'))).toEqual([])
    },
  }],
  ['Verkauf: the ticked rows', {
    route: '/sales',
    page: <SalesListPage />,
    routes: (active) => [{
      method: 'GET',
      match: /^\/sales\/deals$/,
      handler: () => ({
        items: [{
          id: `deal-${active()}`, entityType: 'offer', number: 'O-000011', status: 'draft', offerId: 'o-1', offerNumber: 'O-000011',
          contactLabel: `Kunde ${active()}`, vehicleLabel: 'Skoda Octavia', vehicleChangedAt: null, grossPrice: '31900.00', margin: '2100.00',
          documentsCount: 0, createdAt: NOW, updatedAt: NOW,
        }],
        nextCursor: null, total: 1, totalIsEstimate: false,
      }),
    }],
    choose: async () => {
      await user.click(await screen.findByRole('checkbox', { name: t('common.selectRowLabel', { label: 'O-000011 · Kunde nord' }) }))
      await screen.findByText(t('salesList.selection.copyIds'))
    },
    loaded: () => screen.findByText('Kunde sued'),
    gone: () => {
      expect(screen.queryByText(t('salesList.selection.copyIds'))).toBeNull()
      for (const box of screen.getAllByRole('checkbox')) expect(box).not.toBeChecked()
    },
  }],
  ['Teile ohne Auftrag: the parts and the number of the last write-off', {
    route: '/parts/without-order',
    page: <WithoutOrderListPage />,
    routes: () => {
      const row = (betrieb: Betrieb) => ({
        id: `row-${betrieb}`, cause: 'surplus', articleId: 'a-1', articleNumber: `ZK-${betrieb}`, articleName: 'Zündkerze', unit: 'Stk',
        locationId: 'l-1', locationName: 'Hauptsitz', purchaseOrderId: 'po-1', purchaseOrderNumber: 'TB-2026-00007', supplierContactId: 'c-9',
        supplierName: 'Teile Muster AG', cameWithOrderNumber: null, quantity: '2.000', since: NOW, cost: { unitValue: '12.5000', value: '25.0000' },
      })
      return [
        { method: 'GET', match: /\/parts\/without-order$/, handler: ({ pathname }) => ({ items: [row(of(pathname))], writeOffReasonsListed: false }) },
        {
          method: 'POST',
          match: /^\/dealerships\/nord\/parts\/without-order\/row-nord\/write-off$/,
          handler: () => ({ id: 'w-1', documentNumber: 'AS-2026-00001', quantity: '1', reason: 'x', remaining: row('nord') }),
        },
      ]
    },
    choose: async () => {
      await screen.findByText('ZK-nord')
      await user.click(screen.getByRole('button', { name: t('common.rowActionsLabel') }))
      await user.click(await screen.findByRole('menuitem', { name: new RegExp(t('parts.withoutOrder.rowMenu.writeOff')) }))
      const dialog = await screen.findByRole('dialog')
      await user.type(within(dialog).getByLabelText(new RegExp(t('parts.withoutOrder.writeOff.reasonTyped'))), 'x')
      await user.click(within(dialog).getByRole('button', { name: t('parts.withoutOrder.writeOff.submit') }))
      await screen.findByText(t('parts.withoutOrder.writeOff.done', { number: 'AS-2026-00001' }))
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    },
    loaded: () => screen.findByText('ZK-sued'),
    gone: () => {
      expect(screen.queryByText('ZK-nord')).toBeNull()
      expect(screen.queryByText(/AS-2026-00001/)).toBeNull()
    },
  }],
]

describe.each(PAGES)('after a switch of the Betrieb — %s', (_, page) => {
  it('is gone, and the page is not left', async () => {
    const backend = install(page.routes)
    await open(page.route, page.page)
    await page.choose()

    await switchTo('sued')
    await switchedTo('sued')
    await page.loaded()

    page.gone(backend)
    expect(session()).toHaveTextContent(`sued ${page.route}`)
    expect(screen.queryByText(t('common.discardQuestion.title'))).toBeNull() // nothing was typed
  })
})

/** A page with something of its own in it, and a count of how often it was mounted. */
let mounts = 0
function Probe() {
  const [pressed, setPressed] = useState(false)
  useState(() => { mounts += 1 })
  return <button onClick={() => setPressed(true)}>{pressed ? 'pressed' : 'not pressed'}</button>
}

describe('what a switch leaves alone (KAN-1655)', () => {
  it('a refused switch keeps the page as it stands', async () => {
    install(() => [], true)
    await open('/probe', <Probe />)
    await user.click(await screen.findByRole('button', { name: 'not pressed' }))
    mounts = 0

    await switchTo('sued')
    await screen.findByText(t('shell.switchDealershipError.notAMember'))

    expect(screen.getByRole('button', { name: 'pressed' })).toBeInTheDocument()
    expect(mounts).toBe(0)
  })
})

describe('typed entries (KAN-1655, ADR-401)', () => {
  const question = () => screen.findByRole('dialog', { name: t('common.discardQuestion.title') })
  const newBetrieb = () => screen.findByRole('textbox', { name: (name) => name.startsWith(t('onboarding.group.newName')) })
  const switches = (backend: FakeBackend) => backend.callsTo(/^\/auth\/switch-dealership$/, 'POST')

  it('on a page that asks before it is left, the switch asks too: «Weiter bearbeiten» stays, «Verwerfen» switches', async () => {
    const backend = install(() => [])
    await open('/platform/dealerships/onboarding', <OnboardingPage />)
    await user.type(await newBetrieb(), 'Neue Garage')

    await switchTo('sued')
    await user.click(within(await question()).getByRole('button', { name: t('common.discardQuestion.keep') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await newBetrieb()).toHaveValue('Neue Garage')
    expect(switches(backend)).toHaveLength(0)

    await switchTo('sued')
    await user.click(within(await question()).getByRole('button', { name: t('common.discardQuestion.discard') }))
    await switchedTo('sued')
    expect(await newBetrieb()).toHaveValue('')
    expect(switches(backend)).toHaveLength(1)
  })

  it('a changed section of «Verwaltung» asks, a saved or untouched one does not', async () => {
    const backend = install(() => [
      { method: 'PATCH', match: /\/publishing-profile$/, handler: () => ({ ...(publishing()[0].handler({ pathname: '/dealerships/nord/publishing-profile' } as never) as object), websiteDomain: 'nord.ch', version: 5 }) },
      ...publishing(),
    ])
    await open('/administration/sales/publishing', <PublishingPage />)
    const domain = () => screen.findByRole('textbox', { name: (name) => name.startsWith('Domain der Website') })
    await user.type(await domain(), 'nord.ch')

    await switchTo('sued')
    await user.click(within(await question()).getByRole('button', { name: t('common.discardQuestion.keep') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await domain()).toHaveValue('nord.ch')

    const section = (await domain()).closest('section, .mantine-Card-root') as HTMLElement
    await user.click(within(section).getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(backend.callsTo(/\/publishing-profile$/, 'PATCH')).toHaveLength(1))
    await within(section).findByText(t('business.saved'))

    await switchTo('sued')
    await switchedTo('sued')
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
