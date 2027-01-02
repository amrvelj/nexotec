/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, posix, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-636 (ADR-161): the frontend follows the modules a user knows. A module's
// pages, components, hooks, options and tests live in src/modules/<module>/,
// and its index.ts is its one door. This guard holds three rules:
//
// 1. Production code outside a module imports it only through its index.ts.
//    Two kinds of file may reach in: the router (App.tsx), which lazy-loads a
//    module's pages by path so each route stays its own chunk (KAN-233), and
//    test code (a test, a spec, a test helper), which renders what it tests.
//    That holds between modules too.
// 2. Every module folder has an index.ts and an entry in MODULE_WORDS — the
//    words its file names carry — and every entry names a module folder.
// 3. Once a module has moved, none of its files stays behind: no file outside
//    src/modules/ (src/api and src/i18n are shared, src/architecture holds the
//    guards) carries one of the module's words in its name, and no path a move
//    mapping in scripts/module-moves/ moved away from exists again. Every
//    path a mapping moved to exists, unless a later mapping moved it on
//    (step 3 renamed a Vehicle 360 test, step 4 moved it into vehicle).
//    The last module moved on 2026-12-27, so the old roots themselves are
//    gone: no file at all lies in src/pages/, components/, hooks/ or utils/.
// 4. A module's index.ts never re-exports (or imports) from its own pages/.
//    Rollup keeps a re-exported module even when its exports go unused, so a
//    door that names a page pulls the page into every chunk that imports the
//    door — the eager shell's included. A content component another module
//    renders lives in the module's components/; what the shell or several
//    modules use lives in src/shared/ (ADR-161 amendment, KAN-636 step 2a).
// 5. A door holds re-exports (`export … from '…'`) and nothing else. The build
//    (vite.config.ts) declares every door free of side effects so a screen
//    that imports one of a module's exports loads that file only, not every
//    file the door names (KAN-636 step 2b); a door with code of its own would
//    make that declaration false.
//
// Modules moved one per PR (scripts/move-to-module.mjs), administration last.
// What the shell or several modules use is in src/shared/ (shared.json); a test
// of several modules' screens is in src/test/screens/.

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const APP_ROOT = join(SRC_ROOT, '..')
const MOVES_DIR = join(APP_ROOT, 'scripts', 'module-moves')

/** Each module folder → the words its file names carry (camelCase, capitalised). */
const MODULE_WORDS: Record<string, string[]> = {
  // Not «Account» or «ConnectedAccounts»: administration's BankAccountDialog, AccountRecoveryPage
  // and UserConnectedAccountsSection carry them (KAN-636 step 6). Not «LegalPages»: config/legalPages.ts
  // holds the addresses the shell links too.
  account: [
    'AccountLayout',
    'AccountProfile',
    'AccountSecurity',
    'AccountConnected',
    'AccountMailbox',
    'AccountSignature',
    'AccountNotifications',
    'AccountPhoto',
    'AccountKeys',
    'MyAccount',
    'ConnectedAccountsTable',
    'Login',
    'Password',
    'InvitationAccept',
    'AuthScreen',
    'NotificationsPage',
    'NotificationInbox',
    'DocumentLink',
    'LegalDocument',
    'TermsOfUse',
    'PrivacyPolicy',
  ],
  // Dealer administration, users, integrations and Nexotec's own screens. Not «Administration»,
  // «Dealership» or «StatusPage» alone: shared/ holds the menu table, the administered Betrieb's hook
  // and the status query, which the shell reads too.
  admin: [
    'AdministrationMenuLayout',
    'AiAdministration',
    'MailAdministration',
    'Advanced',
    'AllDealerships',
    'DealershipFilters',
    'DealershipPatch',
    'BusinessProfile',
    'BusinessAddress',
    'BusinessOptions',
    'BusinessScreens',
    'CompanyData',
    'CopyConfiguration',
    'BankAccount',
    'Branding',
    'BrandColors',
    'Letterhead',
    'LogoSection',
    'Location',
    'OpeningHours',
    'WorkingHours',
    'NumberRange',
    'NumberPattern',
    'LabourRate',
    'PlannerResources',
    'PlannerDialogs',
    'ServicePackage',
    'ArticleGroups',
    'PartsSettings',
    'PartsAdmin',
    'BaseValues',
    'SettingRows',
    'SettingCell',
    'SettingHistory',
    'Publishing',
    'StandardText',
    'UiStrings',
    'Translation',
    'ReferenceData',
    'ReferenceLists',
    'ReadAccess',
    'SecurityPage',
    'Onboarding',
    'Offboarding',
    'SetupChecklist',
    'SetupInProgress',
    'LegalAcceptancePage',
    'UsersList',
    'UserOptions',
    'UserForm',
    'UserDeactivate',
    'UserMemberships',
    'UserRowMenu',
    'UserConnected',
    'Recovery',
    'DataExport',
    'PlatformUsers',
    'PlatformStatus',
    'PlatformLegal',
    'StaffChange',
    'StaffFilters',
    'SupportSessionLog',
    'SupportSessionOptions',
    'Integration',
    'Connection',
  ],
  // KAN-810: the workshop order. Not «Aftersales»: that names the module switch,
  // the entitlement and the labour-rate administration outside the module.
  aftersales: ['ServiceOrder'],
  contact: ['Contact'],
  dashboard: ['Dashboard'],
  // Not "Deal": admin's IntegrationDealerView and useDealershipPatch carry it
  // with another meaning; the deal-workspace files and the deal* tests move by
  // the mapping all the same (KAN-636 step 5).
  // KAN-809: the planner page. Not «Planner» — Dealer Administration's planner
  // resources (S7, A-RULE-0) carry that word and live in modules/admin/.
  planning: ['PlannerDay', 'Booking'],
  // KAN-963: «Teile». Not «Parts» or «Article» alone — Verwaltung › Werkstatt's parts settings
  // (A-RULE-0: `modules/admin/components/partsAdmin/`, `pages/workshop/ArticleGroupsPage.tsx` there) carry them.
  parts: ['ArticlesList', 'ArticleDetail', 'PartsLayout', 'PartsIndex', 'SuppliersList', 'SupplierDetail'],
  sales: ['Offer', 'Contract', 'Sales'],
  stock: ['Stock'],
  valuation: ['Valuation'],
  vehicle: ['Vehicle', 'Catalogue', 'Configurator'],
  // KAN-1873: «Zeit». Verwaltung › Arbeitszeit's screens (`WorkingTimePage`, `AbsenceCategoriesSection`)
  // carry these words too and stay in modules/admin/ (A-RULE-0).
  worktime: ['TimePage', 'Absence', 'SickReport', 'Stamp'],
}

/** Outside src/modules/, these folders may carry a module's word: shared API types, bundles, the guards. */
const NAME_CHECK_EXEMPT_DIRS = ['api/', 'i18n/', 'architecture/']
/** The folders the modules and src/shared/ replaced: no file lies there any more. */
const OLD_ROOTS = ['pages/', 'components/', 'hooks/', 'utils/']

const RESOLVE_SUFFIXES = ['', '.ts', '.tsx', '/index.ts', '/index.tsx']

type Import = { specifier: string; dynamic: boolean }

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (entry === 'node_modules') continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) sourceFiles(full, out)
    else if (/\.tsx?$/.test(entry) && !entry.endsWith('.d.ts')) out.push(full)
  }
  return out
}

const srcRelative = (full: string) => relative(SRC_ROOT, full).split('\\').join('/')

/** Every module specifier a file names: imports, re-exports and `import()` calls. */
export function importsOf(path: string, source: string): Import[] {
  const kind = path.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, false, kind)
  const found: Import[] = []
  const visit = (node: ts.Node) => {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier && ts.isStringLiteral(node.moduleSpecifier)) {
      found.push({ specifier: node.moduleSpecifier.text, dynamic: false })
    } else if (
      ts.isCallExpression(node) &&
      node.expression.kind === ts.SyntaxKind.ImportKeyword &&
      node.arguments.length > 0 &&
      ts.isStringLiteralLike(node.arguments[0])
    ) {
      found.push({ specifier: node.arguments[0].text, dynamic: true })
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

/** The src-relative file a relative specifier names, or null (a package, or nothing there). */
export function resolveImport(importer: string, specifier: string, exists: (path: string) => boolean): string | null {
  if (!specifier.startsWith('.')) return null
  const base = posix.normalize(posix.join(posix.dirname(importer), specifier))
  for (const suffix of RESOLVE_SUFFIXES) {
    if (exists(base + suffix)) return base + suffix
  }
  return null
}

const moduleOf = (path: string): string | null => /^modules\/([^/]+)\//.exec(path)?.[1] ?? null

/** A test, a spec, or a test helper (src/test/, a module's test/). */
export function isTestCode(path: string): boolean {
  return /\.(test|spec)\.tsx?$/.test(path) || path.startsWith('test/') || /^modules\/[^/]+\/test\//.test(path)
}

/** Rule 1: every import that reaches into a module from outside it other than through index.ts. */
export function boundaryViolations(files: Map<string, string>): string[] {
  const exists = (path: string) => files.has(path)
  const out: string[] = []
  for (const [importer, source] of files) {
    if (isTestCode(importer)) continue
    const own = moduleOf(importer)
    for (const { specifier, dynamic } of importsOf(importer, source)) {
      const target = resolveImport(importer, specifier, exists)
      const module = target ? moduleOf(target) : null
      if (!target || !module || module === own) continue
      if (target === `modules/${module}/index.ts` || target === `modules/${module}/index.tsx`) continue
      if (importer === 'App.tsx' && dynamic && target.startsWith(`modules/${module}/pages/`)) continue
      out.push(`${importer}: '${specifier}' reaches into modules/${module}/ past its index.ts`)
    }
  }
  return out.sort()
}

/** Whether a file name carries `word` as a camelCase word: `NewValuationButton`, `valuationOptions` — not `EvaluationTab`. */
export function carriesWord(fileName: string, word: string): boolean {
  const lower = word[0].toLowerCase() + word.slice(1)
  return fileName
    .split('.')
    .slice(0, -1)
    .some((segment) => segment.includes(word) || segment.startsWith(lower))
}

/** Rule 3, by name: a file outside src/modules/ carrying a moved module's word. */
export function leftBehind(paths: string[], moduleWords: Record<string, string[]>): string[] {
  return paths
    .filter((path) => !path.startsWith('modules/') && !NAME_CHECK_EXEMPT_DIRS.some((dir) => path.startsWith(dir)))
    .flatMap((path) => {
      const name = path.split('/').pop()!
      return Object.entries(moduleWords)
        .filter(([, words]) => words.some((word) => carriesWord(name, word)))
        .map(([module]) => `${path} belongs to modules/${module}/`)
    })
    .sort()
}

/** Rule 3, by place: every file in a folder that no longer exists. */
export function inOldRoots(paths: string[]): string[] {
  return paths.filter((path) => OLD_ROOTS.some((root) => path.startsWith(root))).sort()
}

/** Rule 4: every specifier a module's index.ts names that resolves into that module's pages/. */
export function doorReachesPages(files: Map<string, string>): string[] {
  const exists = (path: string) => files.has(path)
  const out: string[] = []
  for (const [path, source] of files) {
    const door = /^modules\/([^/]+)\/index\.tsx?$/.exec(path)
    if (!door) continue
    for (const { specifier } of importsOf(path, source)) {
      const target = resolveImport(path, specifier, exists)
      if (target?.startsWith(`modules/${door[1]}/pages/`)) out.push(`${path}: '${specifier}' names a page; a door exports components, hooks and options only`)
    }
  }
  return out.sort()
}

/** Rule 5: every statement of a module's index.ts that is not a re-export. */
export function doorHoldsMoreThanReExports(files: Map<string, string>): string[] {
  const out: string[] = []
  for (const [path, source] of files) {
    if (!/^modules\/[^/]+\/index\.tsx?$/.test(path)) continue
    const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, false, ts.ScriptKind.TS)
    for (const statement of file.statements) {
      if (ts.isExportDeclaration(statement) && statement.moduleSpecifier) continue
      const line = file.getLineAndCharacterOfPosition(statement.getStart(file)).line + 1
      out.push(`${path}:${line} is not a re-export; a door holds \`export … from '…'\` only`)
    }
  }
  return out.sort()
}

type MoveMapping = { module: string; moves: [string, string][] }

function moveMappings(): MoveMapping[] {
  return readdirSync(MOVES_DIR)
    .filter((name) => name.endsWith('.json'))
    .map((name) => JSON.parse(readFileSync(join(MOVES_DIR, name), 'utf-8')) as MoveMapping)
}

const realFiles = new Map(sourceFiles(SRC_ROOT).map((full) => [srcRelative(full), readFileSync(full, 'utf-8')]))
const moduleFolders = readdirSync(join(SRC_ROOT, 'modules')).filter((name) => statSync(join(SRC_ROOT, 'modules', name)).isDirectory())

describe('frontend modules keep their boundary (KAN-636, ADR-161)', () => {
  it('production code reaches a module only through its index.ts, the router\'s lazy pages aside', () => {
    expect(boundaryViolations(realFiles)).toEqual([])
    // Not vacuous: another module's screens do use valuation, through its door.
    const throughTheDoor = [...realFiles].filter(
      ([path, source]) => moduleOf(path) !== 'valuation' && !isTestCode(path) && importsOf(path, source).some(({ specifier }) => resolveImport(path, specifier, (p) => realFiles.has(p)) === 'modules/valuation/index.ts'),
    )
    expect(throughTheDoor.map(([path]) => path).sort()).toEqual([
      'modules/sales/components/deal-workspace/DealWorkspaceContainers.tsx',
      'modules/sales/pages/ContractDetailPage.tsx',
      'modules/stock/components/stock-detail/EvaluationTab.tsx',
      // «Bewertung anfordern» asks what a new valuation takes (KAN-1649).
      'modules/vehicle/pages/VehicleDetailPage.tsx',
      'modules/vehicle/pages/VehiclesListPage.tsx',
    ])
    // And contact's: the Vehicle 360, the deal workspace, the contract page, the offer workspace, valuation,
    // the purchase's supplier (KAN-465), the workshop order's parties (KAN-810), the stock detail's deals
    // grid (KAN-927), the valuation's «Kontakt zuordnen» create path (KAN-928), the order's «Bestellt bei»
    // (KAN-1265 PR 9a-2), a sold car's «Halter, falls abweichend» (KAN-1378) and Verwaltung's switches for the
    // contact groups (KAN-466).
    const throughContactsDoor = [...realFiles].filter(
      ([path, source]) => moduleOf(path) !== 'contact' && !isTestCode(path) && importsOf(path, source).some(({ specifier }) => /(^|\/)(modules\/)?contact$/.test(specifier) && resolveImport(path, specifier, (p) => realFiles.has(p)) === 'modules/contact/index.ts'),
    )
    expect(throughContactsDoor.map(([path]) => path).sort()).toEqual([
      'modules/admin/components/business/CopyConfigurationSection.tsx',
      'modules/admin/pages/ContactGroupsPage.tsx',
      'modules/aftersales/components/ContactChooseDialog.tsx',
      'modules/sales/components/contract-detail/HandoverRegistration.tsx',
      'modules/sales/components/deal-workspace/DealWorkspaceContainers.tsx',
      'modules/sales/pages/ContractDetailPage.tsx',
      'modules/sales/pages/OfferWorkspacePage.tsx',
      'modules/stock/components/stock-detail/CarPurchaseInPlace.tsx',
      'modules/stock/components/stock-detail/OrderDialog.tsx',
      'modules/stock/components/stock-detail/StockDetailContent.tsx',
      'modules/valuation/components/ValuationAttachContactDialog.tsx',
      'modules/valuation/components/ValuationCreateDialog.tsx',
      'modules/valuation/pages/ValuationDetailPage.tsx',
      'modules/vehicle/components/vehicle-detail/IdentityTab.tsx',
    ])
    // And stock's: the Vehicle 360, the offer detail, the offer workspace and the contract page.
    const throughStocksDoor = [...realFiles].filter(
      ([path, source]) => moduleOf(path) !== 'stock' && !isTestCode(path) && importsOf(path, source).some(({ specifier }) => resolveImport(path, specifier, (p) => realFiles.has(p)) === 'modules/stock/index.ts'),
    )
    expect(throughStocksDoor.map(([path]) => path).sort()).toEqual([
      'modules/sales/pages/ContractDetailPage.tsx',
      'modules/sales/pages/OfferDetailPage.tsx',
      'modules/sales/pages/OfferWorkspacePage.tsx',
      'modules/vehicle/pages/VehicleDetailPage.tsx',
    ])
    // And vehicle's: the configurator's hosts (stock, valuation, the deal workspace), the plate holders of a sold car's
    // plate (KAN-523; its fields and its point of the registration, KAN-1379) and the workshop's (KAN-942),
    // the new workshop order's «Fahrzeug erfassen» (KAN-810), the stock car's customer view — present mode and the
    // page's «Kundenansicht» (KAN-927, KAN-1265 PR 14b) — and the stock car page's key facts (KAN-1265, the fuel and
    // gearbox labels; «Fahrzeugdaten»'s drive label, PR 14b); the stock take-in's own first step and
    // its second (KAN-1263); the purchase's «Konfiguration prüfen», which draws the paid extras (KAN-1265 PR 11).
    const throughVehiclesDoor = [...realFiles].filter(
      ([path, source]) => moduleOf(path) !== 'vehicle' && !isTestCode(path) && importsOf(path, source).some(({ specifier }) => resolveImport(path, specifier, (p) => realFiles.has(p)) === 'modules/vehicle/index.ts'),
    )
    expect(throughVehiclesDoor.map(([path]) => path).sort()).toEqual([
      'modules/aftersales/components/ServiceOrderCreateDialog.tsx',
      'modules/aftersales/components/order-detail/usePlateAnswer.ts',
      'modules/sales/components/contract-detail/PlateFields.tsx',
      'modules/sales/components/contract-detail/RegistrationPoint.tsx',
      'modules/sales/components/contract-detail/RequestInvoiceDialog.tsx',
      'modules/sales/components/deal-workspace/DealWorkspaceContainers.tsx',
      'modules/stock/components/AddToPipelineButton.tsx',
      'modules/stock/components/intake/StockIntakeFactsStep.tsx',
      'modules/stock/components/intake/StockIntakeFindPhase.tsx',
      'modules/stock/components/intake/useIntakeSearch.ts',
      'modules/stock/components/stock-detail/CarCustomerView.tsx',
      'modules/stock/components/stock-detail/CarHero.tsx',
      'modules/stock/components/stock-detail/DetailsTab.tsx',
      'modules/stock/components/stock-detail/PurchaseConfigurationPart.tsx',
      'modules/stock/components/stock-detail/StockConfiguratorContent.tsx',
      'modules/stock/components/stock-detail/carSpecFacts.ts',
      'modules/stock/components/stock-detail/useAttachConfiguration.tsx',
      'modules/valuation/components/NewValuationButton.tsx',
      'modules/valuation/components/ValuationCreateDialog.tsx',
      'modules/valuation/pages/ValuationCreatePage.tsx',
      'modules/valuation/pages/ValuationDetailPage.tsx',
    ])
    // And sales': the Contact 360's offers and contracts tab (the two status labels).
    const throughSalesDoor = [...realFiles].filter(
      ([path, source]) => moduleOf(path) !== 'sales' && !isTestCode(path) && importsOf(path, source).some(({ specifier }) => resolveImport(path, specifier, (p) => realFiles.has(p)) === 'modules/sales/index.ts'),
    )
    expect(throughSalesDoor.map(([path]) => path).sort()).toEqual([
      'modules/contact/components/contact-detail/OffersContractsTab.tsx',
    ])
    // And account's: the router's eager sign-in (KAN-233), the Users screen's view of a user's
    // connected accounts, and the notification inbox the technician's phone draws (KAN-1179).
    const throughAccountsDoor = [...realFiles].filter(
      ([path, source]) => moduleOf(path) !== 'account' && !isTestCode(path) && importsOf(path, source).some(({ specifier }) => resolveImport(path, specifier, (p) => realFiles.has(p)) === 'modules/account/index.ts'),
    )
    expect(throughAccountsDoor.map(([path]) => path).sort()).toEqual([
      'App.tsx',
      'modules/admin/components/users/UserConnectedAccountsSection.tsx',
      'modules/aftersales/pages/WorkshopNotificationsPage.tsx',
    ])
  })

  it('every module folder has an index.ts and its words, and every entry names a folder', () => {
    expect(moduleFolders.length).toBeGreaterThan(0)
    expect(moduleFolders.filter((module) => !existsSync(join(SRC_ROOT, 'modules', module, 'index.ts')))).toEqual([])
    expect([...moduleFolders].sort()).toEqual(Object.keys(MODULE_WORDS).sort())
  })

  it("a module's index.ts names none of its pages", () => {
    expect([...realFiles.keys()].filter((path) => /^modules\/[^/]+\/index\.ts$/.test(path)).length).toBeGreaterThan(0)
    expect(doorReachesPages(realFiles)).toEqual([])
  })

  it("a module's index.ts holds re-exports and nothing else", () => {
    expect(doorHoldsMoreThanReExports(realFiles)).toEqual([])
  })

  it('the old roots hold no file at all', () => {
    const everyFile = readdirSync(SRC_ROOT, { recursive: true, encoding: 'utf-8' }).map((path) => path.split('\\').join('/'))
    expect(everyFile).toContain('modules/admin/index.ts')
    expect(inOldRoots(everyFile)).toEqual([])
  })

  it('no file of a moved module stays outside it', () => {
    expect(leftBehind([...realFiles.keys()], MODULE_WORDS)).toEqual([])
    const mappings = moveMappings()
    // One mapping per module folder, and one for src/shared/ (what the shell or several modules use).
    expect(mappings.map((m) => m.module).sort()).toEqual([...moduleFolders, 'shared'].sort())
    const backAgain = mappings.flatMap((m) => m.moves.filter(([from]) => existsSync(join(APP_ROOT, from))).map(([from]) => from))
    // A target a later mapping moved on is followed to the end of its chain, which must exist;
    // a chain that comes back on itself never ends at a file and fails.
    const next = new Map(mappings.flatMap((m) => m.moves.map(([from, to]) => [from, to] as const)))
    const endsAtAFile = (start: string) => {
      const seen = new Set<string>()
      for (let at: string | undefined = start; at !== undefined && !seen.has(at); at = next.get(at)) {
        if (existsSync(join(APP_ROOT, at))) return true
        seen.add(at)
      }
      return false
    }
    const notThere = mappings.flatMap((m) => m.moves.filter(([, to]) => !endsAtAFile(to)).map(([, to]) => to))
    expect(backAgain).toEqual([])
    expect(notThere).toEqual([])
  })

  describe('the rules bite', () => {
    const tree = (entries: Record<string, string>) => new Map(Object.entries(entries))
    const door = "export { ValuationSourceMarker } from './components/ValuationSourceMarker'\n"
    const valuation = {
      'modules/valuation/index.ts': door,
      'modules/valuation/components/ValuationSourceMarker.tsx': 'export function ValuationSourceMarker() { return null }\n',
      'modules/valuation/pages/ValuationsListPage.tsx': "import { ValuationSourceMarker } from '../components/ValuationSourceMarker'\n",
    }

    it('refuses a production import past index.ts, from the old roots or another module', () => {
      expect(
        boundaryViolations(
          tree({
            ...valuation,
            'components/deal-workspace/X.tsx': "import { ValuationSourceMarker } from '../../modules/valuation/components/ValuationSourceMarker'\n",
            'modules/stock/components/Y.tsx': "export { ValuationSourceMarker } from '../../valuation/components/ValuationSourceMarker'\n",
            'App.tsx': "import { ValuationsListPage } from './modules/valuation/pages/ValuationsListPage'\nconst D = lazyPage(() => import('./modules/valuation/components/ValuationSourceMarker'), 'D')\n",
          }),
        ),
      ).toEqual([
        "App.tsx: './modules/valuation/components/ValuationSourceMarker' reaches into modules/valuation/ past its index.ts",
        "App.tsx: './modules/valuation/pages/ValuationsListPage' reaches into modules/valuation/ past its index.ts",
        "components/deal-workspace/X.tsx: '../../modules/valuation/components/ValuationSourceMarker' reaches into modules/valuation/ past its index.ts",
        "modules/stock/components/Y.tsx: '../../valuation/components/ValuationSourceMarker' reaches into modules/valuation/ past its index.ts",
      ])
    })

    it('lets through the door, the router\'s lazy pages, a module\'s own files and test code', () => {
      expect(
        boundaryViolations(
          tree({
            ...valuation,
            'components/deal-workspace/X.tsx': "import { ValuationSourceMarker } from '../../modules/valuation'\n",
            'App.tsx': "const L = lazyPage(() => import('./modules/valuation/pages/ValuationsListPage'), 'ValuationsListPage')\n",
            'pages/statusBadges.i18n.render.test.tsx': "import { ValuationsListPage } from '../modules/valuation/pages/ValuationsListPage'\n",
            'test/helper.ts': "import { ValuationSourceMarker } from '../modules/valuation/components/ValuationSourceMarker'\n",
            'modules/stock/test/helper.ts': "import { ValuationSourceMarker } from '../../valuation/components/ValuationSourceMarker'\n",
          }),
        ),
      ).toEqual([])
    })

    it("refuses a door that re-exports or imports a page of its own module, and only that", () => {
      expect(
        doorReachesPages(
          tree({
            ...valuation,
            'modules/valuation/index.ts': `${door}export { ValuationsListPage } from './pages/ValuationsListPage'\nimport './pages/ValuationsListPage.tsx'\n`,
            'modules/stock/index.ts': "export { ValuationSourceMarker } from '../valuation'\n",
            'modules/stock/pages/StockPage.tsx': 'export function StockPage() { return null }\n',
            'modules/stock/components/StockCard.tsx': "export { StockPage } from '../pages/StockPage'\n",
          }),
        ),
      ).toEqual([
        "modules/valuation/index.ts: './pages/ValuationsListPage' names a page; a door exports components, hooks and options only",
        "modules/valuation/index.ts: './pages/ValuationsListPage.tsx' names a page; a door exports components, hooks and options only",
      ])
      expect(doorReachesPages(tree(valuation))).toEqual([])
    })

    it('refuses a door with code of its own, a plain import included', () => {
      expect(
        doorHoldsMoreThanReExports(
          tree({
            ...valuation,
            'modules/valuation/index.ts': `${door}import './components/ValuationSourceMarker'\nexport const x = 1\nexport type { Y } from './components/Y'\n`,
          }),
        ),
      ).toEqual([
        "modules/valuation/index.ts:2 is not a re-export; a door holds `export … from '…'` only",
        "modules/valuation/index.ts:3 is not a re-export; a door holds `export … from '…'` only",
      ])
      expect(doorHoldsMoreThanReExports(tree(valuation))).toEqual([])
    })

    it('a comment or a string naming a path is not an import', () => {
      expect(importsOf('X.tsx', "// import { A } from './modules/valuation/components/A'\nconst s = \"from './modules/valuation/pages/B'\"\n")).toEqual([])
    })

    it('refuses any file in an old root, whatever its name, and no other', () => {
      expect(
        inOldRoots(['pages/X.tsx', 'components/a/b.ts', 'hooks/useX.ts', 'utils/reasons.json', 'modules/admin/pages/X.tsx', 'modules/admin/components/Y.tsx', 'shared/useX.ts', 'App.tsx']),
      ).toEqual(['components/a/b.ts', 'hooks/useX.ts', 'pages/X.tsx', 'utils/reasons.json'])
    })

    it('finds a file left behind by its name, as a camelCase word only', () => {
      expect(
        leftBehind(
          [
            'pages/ValuationFooPage.tsx',
            'components/valuationThing.ts',
            'components/NewValuationButton.tsx',
            'pages/statusBadges.valuation.render.test.tsx',
            'components/stock-detail/EvaluationTab.tsx',
            'api/types.ts',
            'i18n/locales/de/valuationCreate.json',
            'modules/valuation/pages/ValuationsListPage.tsx',
          ],
          { valuation: ['Valuation'] },
        ),
      ).toEqual([
        'components/NewValuationButton.tsx belongs to modules/valuation/',
        'components/valuationThing.ts belongs to modules/valuation/',
        'pages/ValuationFooPage.tsx belongs to modules/valuation/',
        'pages/statusBadges.valuation.render.test.tsx belongs to modules/valuation/',
      ])
    })
  })
})
