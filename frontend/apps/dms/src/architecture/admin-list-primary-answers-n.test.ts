/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-946 (E2E 2026-12-03, «N» does nothing): § Keyboard's `N` clicks the screen's one «Neu …»
// action, which the kit marks on `PrimaryActionButton` only. PR-3 marked the module lists; the
// administration lists kept a plain Mantine `Button`, so `N` did nothing there and the button had
// neither the filled violet nor the `Plus` of § Page header actions. Anto, 2026-12-15 (option 1):
// `N` on list pages only, never a detail screen's business step.
//
// Each administration list below names the one create action of its header (its label key). The
// action must be a `PrimaryActionButton`, so the page answers `N`. Left out on purpose: section
// buttons on settings pages with several lists (labour rates, planner resources, parts settings,
// article groups, banking), detail screens, «Zugang gewähren» (platform users) and «Veröffentlichen»
// (legal documents), which are business steps, not «Neu …».

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const read = (rel: string) => readFileSync(join(SRC_ROOT, rel), 'utf8')

const ADMIN_LIST_CREATE_ACTIONS: ReadonlyArray<{ page: string; label: string }> = [
  { page: 'modules/admin/pages/UsersListPage.tsx', label: 'usersAdmin.invite' },
  { page: 'modules/admin/pages/LocationsListPage.tsx', label: 'locations.new' },
  { page: 'modules/admin/pages/StandardTextsPage.tsx', label: 'standardTexts.newText' },
  { page: 'modules/admin/pages/ServicePackagesPage.tsx', label: 'serviceCatalogue.add' },
  { page: 'modules/admin/pages/ReferenceDataPage.tsx', label: 'referenceData.create.trigger' },
  // KAN-1872: «Arbeitszeit» shows one of its three lists at a time, so one of these buttons.
  { page: 'modules/admin/components/workingTime/BreaksSection.tsx', label: 'workingTime.breaks.add' },
  { page: 'modules/admin/components/workingTime/TemplatesSection.tsx', label: 'workingTime.templates.add' },
  { page: 'modules/admin/components/workingTime/AbsenceCategoriesSection.tsx', label: 'workingTime.categories.add' },
  { page: 'modules/admin/pages/PlatformStatusPage.tsx', label: 'statusPage.platform.new' },
]

/** The JSX element whose children render `t('<label>')` first: the tag the next closing tag names. */
function elementRendering(source: string, label: string): string | null {
  const at = source.indexOf(`{t('${label}')}`)
  if (at < 0) return null
  const match = /^\s*<\/([A-Za-z.]+)>/.exec(source.slice(at + `{t('${label}')}`.length))
  return match ? match[1] : null
}

describe('the administration lists\' «Neu …» answers N (KAN-946)', () => {
  it.each(ADMIN_LIST_CREATE_ACTIONS)('$page: «$label» is the PrimaryActionButton', ({ page, label }) => {
    const source = read(page)
    expect(elementRendering(source, label), `${page} renders ${label}`).toBe('PrimaryActionButton')
  })
})
