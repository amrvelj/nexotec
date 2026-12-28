/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { functionBody, reachesRequest, skipBalanced, WRITES } from './requestReach'

// KAN-1700 (ADR-466, KAN-1688) — a dialog that is sending is held: closed in that moment, its
// refusal is never seen, and a change that did not happen looks as if it had. The kit's `FormDialog`
// and `SendMessageDialog` do it themselves; a screen that draws a bare Mantine `<Modal>` does it with
// the kit's `useHoldWhileSending`. So every bare `<Modal>`, in the app and in the kit, is either held —
// its `onClose` and `closeButtonProps` come from the hook, no button in it closes past the hook, and
// what the hook says after thirty seconds without an answer is drawn — or it sends nothing and is named
// here with what it is instead. A named one that reaches a write after all is refused too.
// Keyed by file and the Modal's `title` expression.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const KIT_ROOT = join(APP_ROOT, '../../../packages/ui-kit/src')
const shown = (file: string) => (file.startsWith(KIT_ROOT) ? `ui-kit/${relative(KIT_ROOT, file)}` : relative(APP_ROOT, file))

const SENDS_NOTHING: Record<string, string> = {
  "modules/admin/components/ConnectionUsageModal.tsx: t('integrationsList.usageModal.title', { name: connection.displayName })":
    'a read: the requests of a period, counted',
  "modules/admin/components/labourRates/LabourRateDialogs.tsx: t('labourRates.agreementDialog.chooseContact')":
    'a chooser: the pick goes into the form that opened it, which is a FormDialog',
  "modules/admin/components/plannerResources/PlannerDialogs.tsx: t('plannerResources.resourceDialog.choosePerson')":
    'a chooser: the pick goes into the form that opened it, which is a FormDialog',
  'modules/admin/components/plannerResources/PlannerDialogs.tsx: title': 'a read: a working week, for who may not write it',
  "modules/admin/pages/IntegrationDealerView.tsx: t('integrationsList.deliveryReports.title', { provider: provider.displayName })":
    'a hand-over: read-only values to copy into Meta, shown once the connection stands',
  "modules/admin/pages/IntegrationDealerView.tsx: t('integrationsList.connectModal.title', { provider: provider.displayName })":
    'a notice: the connection stands, one of its secrets was refused',
  "modules/aftersales/pages/ServiceOrderDetailPage.tsx: t('serviceOrder.history.title')": "a read: the order's history",
  'modules/contact/components/ContactPickerDialog.tsx: title':
    'a chooser: every caller closes it with the pick and saves on its own page, where the answer is said',
  "modules/parts/components/ArticleShelfDialogs.tsx: t('parts.shelf.keepTitle')": 'a notice: nothing is left to choose',
  "modules/sales/components/SalesVersionsSection.tsx: compared ? t('salesDocuments.versions.compareTitle', { n: compared.versionNumber }) : ''":
    'a read: two versions side by side',
  "modules/stock/components/stock-detail/CarPurchaseInPlace.tsx: t('stockDetail.purchase.supplier.search')":
    'a chooser: the pick goes into the form that opened it',
  "modules/stock/components/stock-detail/OrderDialog.tsx: t('stockDetail.purchase.supplier.search')":
    'a chooser: the pick goes into the form that opened it, which is a FormDialog',
  "modules/stock/components/stock-detail/PurchaseStornoDialog.tsx: t('stockDetail.purchase.storno.stillListedTitle')":
    'a notice after the cancellation went through: the car is still listed',
  "modules/valuation/components/ValuationCreateDialog.tsx: t('valuationCreate.searchContact')":
    'a chooser: the pick goes into the form that opened it, which is a FormDialog',
  "shared/routes/LegalAcceptancePrompt.tsx: t('setup.acceptance.promptTitle')": 'a prompt: it leads to the page that accepts',
  'ui-kit/components/DiscardQuestion.tsx: title': 'a question: the answer is an act of the screen, not a request',
  'ui-kit/shell/GlobalSearch.tsx: ?': 'a search: the pick opens a record',
  'ui-kit/shell/ShortcutSheet.tsx: labels.title': 'a read: the list of shortcuts',
}

interface BareModal {
  key: string
  /** The opening tag. */
  tag: string
  /** From the opening tag to the closing one. */
  block: string
  /** The component that draws it, then the whole file: a name is looked up in the component first. */
  scope: string
  component: string
}

/** The expression of a prop of an opening tag, brace-aware, or null. */
function propOf(tag: string, name: string): string | null {
  const at = new RegExp(`\\s${name}=\\{`).exec(tag)
  if (!at) return null
  const open = at.index + at[0].length - 1
  return tag.slice(open + 1, skipBalanced(tag, open) - 1).trim()
}

/** The end of the opening tag that starts at `start`: the first `>` outside braces. */
function endOfTag(source: string, start: number): number {
  for (let i = start; i < source.length; i++) {
    if (source[i] === '{') i = skipBalanced(source, i) - 1
    else if (source[i] === '>') return i + 1
  }
  return source.length
}

// A component's own declaration, at the start of a line.
const COMPONENT = /^(?:export\s+)?(?:default\s+)?(?:function|const)\s+[A-Za-z]\w*/gm

function bareModals(file: string, source: string): BareModal[] {
  const starts = [...source.matchAll(COMPONENT)].map((m) => m.index)
  return [...source.matchAll(/<Modal\b/g)].map((match) => {
    const tag = source.slice(match.index, endOfTag(source, match.index))
    const close = tag.endsWith('/>') ? match.index + tag.length : source.indexOf('</Modal>', match.index)
    const from = starts.filter((start) => start < match.index).pop() ?? 0
    const component = source.slice(from, starts.find((start) => start > match.index))
    return {
      key: `${file}: ${propOf(tag, 'title')?.replace(/\s+/g, ' ') ?? '?'}`,
      tag,
      block: source.slice(match.index, close),
      scope: `${component}\n${source}`,
      component,
    }
  })
}

/** The names a component gives what the hook returns: its close, its close button's props, its words. */
function holdsOf(component: string): { close: string; closeButtonProps: string; noAnswer: string; raw: string }[] {
  return [...component.matchAll(/const\s+(\{[^}]*\}|\w+)\s*=\s*useHoldWhileSending\(/g)].map((match) => {
    const open = match.index + match[0].length - 1
    const args = component.slice(open, skipBalanced(component, open))
    const raw = /\bonClose:\s*([\w.]+)\s*[,}\n]/.exec(args)?.[1] ?? (/\bonClose\b(?!:)/.test(args) ? 'onClose' : '')
    const named = (field: string) => {
      if (!match[1].startsWith('{')) return `${match[1]}.${field}`
      const alias = new RegExp(`\\b${field}(?::\\s*(\\w+))?`).exec(match[1])
      return alias ? (alias[1] ?? field) : ''
    }
    return { close: named('close'), closeButtonProps: named('closeButtonProps'), noAnswer: named('noAnswer'), raw }
  })
}

const mentions = (code: string, name: string) => name !== '' && new RegExp(`(?<!\\w|\\w\\.)${name.replace('.', '\\.')}(?![\\w])`).test(code)

/** The sources of the components a block draws: from the same file, or a file imported by a relative path. */
function childrenOf(path: string, source: string, block: string): string[] {
  const drawn = new Set([...block.matchAll(/<([A-Z]\w+)\b/g)].map((m) => m[1]))
  drawn.delete('Modal')
  const sources = [...drawn].map((name) => functionBody(source, name)).filter((body): body is string => body !== null)
  for (const imported of source.matchAll(/import\s*\{([^}]*)\}\s*from\s*['"](\.[^'"]+)['"]/g)) {
    const names = imported[1].split(',').map((name) => name.trim().replace(/^type\s+/, ''))
    if (!names.some((name) => drawn.has(name))) continue
    const child = [`${imported[2]}.tsx`, `${imported[2]}/index.tsx`].map((spelling) => join(dirname(path), spelling)).find(existsSync)
    if (child) sources.push(readFileSync(child, 'utf8'))
  }
  return sources
}

/** Why a bare Modal is not held, or null when it is. */
function notHeld(modal: BareModal, children: string[]): string | null {
  const onClose = propOf(modal.tag, 'onClose')
  const hold = holdsOf(modal.component).find((candidate) => candidate.close === onClose)
  if (!hold) return 'its onClose is not useHoldWhileSending’s'
  if (!mentions(propOf(modal.tag, 'closeButtonProps') ?? '', hold.closeButtonProps)) return 'its ✕ is not greyed (closeButtonProps)'
  if (hold.raw && new RegExp(`\\son[A-Z]\\w*=\\{\\s*(?:\\(\\)\\s*=>\\s*)?${hold.raw.replace('.', '\\.')}(?:\\(\\))?\\s*\\}`).test(modal.block))
    return `a button in it calls ${hold.raw}, past the hold`
  if (!mentions(modal.block, hold.noAnswer) && !children.some((child) => /\bnoAnswer\b|<Wizard\b|<FormDialog\b/.test(child)))
    return 'it does not say that no answer came (noAnswer)'
  return null
}

/** Whether a bare Modal sends something: by its own handlers, through a component it draws, or by the sign of it — a
 * button or a list that waits for a save. */
function sends(modal: BareModal, children: string[]): boolean {
  return (
    reachesRequest(modal.scope, modal.block, WRITES) ||
    children.some((child) => WRITES.test(child)) ||
    /\b(?:loading|saving|submitting)=\{[^}]*(?:[Pp]ending|[Ss]ubmitting|[Ss]aving|[Ss]ending)\b/.test(modal.block)
  )
}

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

/** What is wrong with the bare Modals of one file. */
function offencesOf(path: string, file: string, source: string, named: Set<string>): string[] {
  return bareModals(file, source).flatMap((modal) => {
    const children = childrenOf(path, source, modal.block)
    const why = notHeld(modal, children)
    if (why === null) return []
    if (!(modal.key in SENDS_NOTHING)) return [`${modal.key} — ${why}`]
    named.add(modal.key)
    return sends(modal, children) ? [`${modal.key} — named as sending nothing, and it sends`] : []
  })
}

describe('a bare Modal that sends is held while it sends (KAN-1700)', () => {
  const named = new Set<string>()
  const offences = [...productionTsx(APP_ROOT), ...productionTsx(KIT_ROOT)].flatMap((path) =>
    offencesOf(path, shown(path), readFileSync(path, 'utf8'), named),
  )

  it('every bare Modal is held by useHoldWhileSending, or is named with why it sends nothing', () => {
    expect(offences).toEqual([])
  })

  it('every named one still exists (the list only shrinks)', () => {
    expect(Object.keys(SENDS_NOTHING).filter((key) => !named.has(key))).toEqual([])
  })

  it('the wizard, trusted to say that no answer came, does', () => {
    expect(/\{noAnswer\}/.test(readFileSync(join(KIT_ROOT, 'wizard/Wizard.tsx'), 'utf8'))).toBe(true)
  })

  // The reader itself, on what a dialog may look like.
  const dialog = (inside: { hook?: string; onClose: string; props?: string; cancel: string; said?: string }) => `
function Dialog({ onClose }: Props) {
  const submit = async () => { await api.post<Read>(path, body) }
  ${inside.hook ?? ''}
  return (
    <Modal opened onClose={${inside.onClose}} title={title} ${inside.props ?? ''}>
      ${inside.said ?? ''}
      <Button onClick={${inside.cancel}}>{cancel}</Button>
      <Button onClick={() => void submit()} loading={submitting}>{ok}</Button>
    </Modal>
  )
}
`
  const HOOK = 'const hold = useHoldWhileSending({ opened: true, submitting, onClose })'
  const HELD = { hook: HOOK, onClose: 'hold.close', props: 'closeButtonProps={hold.closeButtonProps}', cancel: 'hold.close', said: '{hold.noAnswer}' }
  const read = (source: string) => offencesOf(join(APP_ROOT, 'x.tsx'), 'x.tsx', source, new Set())

  it('accepts a held dialog, whichever way the hook is read', () => {
    expect(read(dialog(HELD))).toEqual([])
    const taken = 'const { close: leave, closeButtonProps, noAnswer } = useHoldWhileSending({ opened, submitting, onClose: () => { reset(); onClose() } })'
    expect(read(dialog({ hook: taken, onClose: 'leave', props: "closeButtonProps={{ ...closeButtonProps, 'aria-label': x }}", cancel: 'leave', said: '{noAnswer}' }))).toEqual([])
  })

  it.each([
    ['nothing holds it', { onClose: 'onClose', cancel: 'onClose' }, 'onClose is not useHoldWhileSending'],
    ['its ✕ is not greyed', { ...HELD, props: '' }, 'closeButtonProps'],
    ['«Abbrechen» goes past the hold', { ...HELD, cancel: 'onClose' }, 'past the hold'],
    ['«Abbrechen» goes past the hold, in an arrow', { ...HELD, cancel: '() => onClose()' }, 'past the hold'],
    ['nobody is told that no answer came', { ...HELD, said: '' }, 'noAnswer'],
  ])('refuses one where %s', (_what, inside, why) => {
    const found = read(dialog(inside))
    expect(found).toHaveLength(1)
    expect(found[0]).toContain(why)
  })

  it('sees what a dialog sends: by its own handler, through a component it draws, and by a list that waits', () => {
    const modal = (source: string) => bareModals('x.tsx', source)[0]
    const plain = 'function A() {\n  return <Modal opened onClose={onClose} title={title}><Picker rows={rows} onSelect={pick} /></Modal>\n}\n'
    expect(sends(modal(plain), [])).toBe(false)
    expect(sends(modal(`${plain}const pick = (row: Row) => {\n  save.mutate(row.id)\n}\n`), [])).toBe(true)
    expect(sends(modal(plain), ["const x = () => api.post('/contacts', body)"])).toBe(true)
    expect(sends(modal(plain.replace('rows={rows}', 'rows={rows} loading={search.isFetching || saving}')), [])).toBe(true)
  })
})
