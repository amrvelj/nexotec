/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-946 — every screen has one `h1`, its name (UI/UX Specification, § Typography: «Screen H1, one per
// screen»). Before, a list's title was an `h2` and a detail screen had no heading at all, so nobody who
// moves by headings found where a page begins. The kit's `PageTitle` draws it; a detail screen's comes with
// `DetailHeader`, the phone's with `PhoneShell`, a sign-in screen's with `AuthScreen`. This reads each
// routed page's own file: a page whose title stands elsewhere is named below with the file that draws it.
// How many are on screen at once is the render tests' to say (`pageTitle.kan946.render.test.tsx`).

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const read = (path: string) => readFileSync(join(SRC, path), 'utf-8')

const DRAWS_TITLE = /<(PageTitle|DetailHeader|PhoneShell|AuthScreen|LegalDocument)\b|component="h1"/

const MENU = 'modules/admin/pages/administration/AdministrationMenuLayout.tsx'
const SECTION = 'modules/admin/pages/administration/AdvancedSectionLayout.tsx'
const ACCOUNT = 'modules/account/pages/AccountLayout.tsx'

/** Page → the file that draws its title, or a reason why it has none. */
const TITLE_ELSEWHERE: Record<string, { drawnBy: string } | { none: string }> = {
  LocationsListPage: { drawnBy: MENU },
  UsersListPage: { drawnBy: MENU },
  WorkingTimePage: { drawnBy: MENU },
  ReadAccessPage: { drawnBy: MENU },
  ContactGroupsPage: { drawnBy: MENU },
  StandardTextsPage: { drawnBy: MENU },
  PublishingPage: { drawnBy: MENU },
  StockSettingsPage: { drawnBy: MENU },
  ValuationSettingsPage: { drawnBy: MENU },
  LabourRatesPage: { drawnBy: MENU },
  ServicePackagesPage: { drawnBy: MENU },
  PlannerResourcesPage: { drawnBy: MENU },
  ArticleGroupsPage: { drawnBy: MENU },
  PartsSettingsPage: { drawnBy: MENU },
  ReferenceDataPage: { drawnBy: MENU },
  AllDealershipsPage: { drawnBy: MENU },
  AccountRecoveryPage: { drawnBy: MENU },
  TranslationsPage: { drawnBy: MENU },
  OnboardingPage: { drawnBy: MENU },
  BusinessAddressPage: { drawnBy: MENU },
  BrandingPage: { drawnBy: SECTION },
  LetterheadPage: { drawnBy: SECTION },
  AiAdministrationPage: { drawnBy: SECTION },
  MailAdministrationPage: { drawnBy: SECTION },
  NumberRangesPage: { drawnBy: SECTION },
  CompanyDataPage: { drawnBy: SECTION },
  SecurityPage: { drawnBy: SECTION },
  BaseValuesPage: { drawnBy: SECTION },
  SetupChecklistPage: { drawnBy: SECTION },
  PlatformLegalDocumentsPage: { drawnBy: MENU },
  SupportSessionLogPage: { drawnBy: SECTION },
  DataExportPage: { drawnBy: SECTION },
  PlatformOffboardingPage: { drawnBy: MENU },
  AccountProfilePage: { drawnBy: ACCOUNT },
  AccountSecurityPage: { drawnBy: ACCOUNT },
  AccountConnectedAccountsPage: { drawnBy: ACCOUNT },
  AccountMailboxPage: { drawnBy: ACCOUNT },
  AccountSignaturePage: { drawnBy: ACCOUNT },
  AccountNotificationsPage: { drawnBy: ACCOUNT },
  NotificationsPage: { drawnBy: 'modules/account/components/NotificationInbox.tsx' },
  ContactDetailPage: { drawnBy: 'modules/contact/components/contact-detail/ContactDetailContent.tsx' },
  StockDetailPage: { drawnBy: 'modules/stock/components/stock-detail/StockDetailContent.tsx' },
  PartsLayout: { none: 'the tab bar; each tab’s page carries its own title' },
  ContactCreatePage: { none: 'only a dialog, which has its own title' },
  OfferCreateRedirectPage: { none: 'creates the draft and leaves' },
  PartsIndexRedirect: { none: 'a redirect' },
  IntegrationsRedirect: { none: 'a redirect' },
}

const LAZY_PAGE = /const (\w+) = lazyPage\(\s*\(\) => import\('\.\/([^']+)'\),/g

const PAGES = [...read('App.tsx').matchAll(LAZY_PAGE)].map(([, name, path]) => ({ name, path: `${path}.tsx` }))

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return entry.name === 'test' ? [] : sources(path)
    return /\.tsx$/.test(entry.name) && !/\.test\./.test(entry.name) ? [path] : []
  })
}

describe('every screen has a page title', () => {
  it('reads the routed pages (not vacuous)', () => {
    expect(PAGES.length).toBeGreaterThan(60)
    expect(PAGES.every(({ path }) => existsSync(join(SRC, path)))).toBe(true)
  })

  it('a routed page draws its title, or says who does', () => {
    const without = PAGES.filter(({ name, path }) => {
      const elsewhere = TITLE_ELSEWHERE[name]
      if (!elsewhere) return !DRAWS_TITLE.test(read(path))
      return 'drawnBy' in elsewhere && !DRAWS_TITLE.test(read(elsewhere.drawnBy))
    }).map(({ name }) => name)
    expect(without).toEqual([])
  })

  it('names only pages that are routed', () => {
    const routed = new Set(PAGES.map(({ name }) => name))
    expect(Object.keys(TITLE_ELSEWHERE).filter((name) => !routed.has(name))).toEqual([])
  })

  it('no screen draws a page title of its own beside the kit’s', () => {
    const own = sources(SRC)
      .filter((path) => /<Title\s+order=\{(1\}|2\}>)/.test(readFileSync(path, 'utf-8')))
      .map((path) => relative(SRC, path))
    expect(own).toEqual([])
  })
})
