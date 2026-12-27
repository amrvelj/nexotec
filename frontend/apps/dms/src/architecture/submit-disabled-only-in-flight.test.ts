/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-847 — UI/UX Specification (Forms), verbatim: «The submit button is disabled only while a
// request is in flight, never because the form is incomplete … Let the user submit and show
// them what is wrong.» A dialog says what is missing on submit (`shared/useMissingFields`) and
// sends nothing. Anto, 28.11.2026: confirmation ticks and an unchanged value count too — one
// rule everywhere, no exception list. So `submitDisabled` may only be bound to a name that is
// an in-flight state: one ending in `Pending`, `pending` or `submitting`/`Submitting`.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
// The kit's own dialogs (SendMessageDialog …) are held to the same rule; keys under it read `ui-kit/…`.
const KIT_ROOT = join(APP_ROOT, '../../../packages/ui-kit/src')
const shown = (file: string) => (file.startsWith(KIT_ROOT) ? `ui-kit/${relative(KIT_ROOT, file)}` : relative(APP_ROOT, file))

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

const IN_FLIGHT = /^!?\(?[\w.]*(?:[Pp]ending|[Ss]ubmitting)\)?$/

// A `<Button>` inside a dialog (a file that renders a Mantine `<Modal>` or the kit's
// `<FormDialog>`) is held to the same rule: its `disabled` names a request in flight, or it
// is listed here with why it is not a form held back for being incomplete. Keyed by file and
// the exact expression; the list may only shrink.
const NOT_A_HELD_BACK_FORM: Record<string, string> = {
  'modules/admin/pages/PlatformOffboardingPage.tsx: current.refusal !== null': 'opens the confirmation; the refusal is shown beside it',
  'modules/admin/pages/SetupChecklistPage.tsx: !data.readyForActivation || !data.legalDocumentsFinal': 'opens the activation dialog; the checklist above says what is open (KAN-1267: what activation waits for)',
  'ui-kit/components/FormDialog.tsx: submitDisabled': 'the kit passes its prop through; every caller binding it is checked by the test above',
  'ui-kit/components/SendMessageDialog.tsx: stateBlocks':
    'the options are loading or failed, no channel is connected, or the chosen one is blocked — each said in the dialog',
  'modules/stock/components/stock-detail/ChannelPublishCard.tsx: blocked': "publish to a channel: the server's blocking conditions, named in the banner above the cards (PublishingTab); not a dialog submit",
}

// KAN-868 — the same rule outside dialogs: a `<Button loading=…>` is a request button (a page's
// «Speichern», an upload, the wizard's «Weiter»), so its `disabled` names a request in flight, or
// it is listed here with why it is not a form held back. A permission (the user may not write
// here) or a refusal already shown on screen is not a form held back. Anto, 29.11.2026: a save
// with nothing changed is clickable and says «Keine Änderungen»; an upload without a file and a
// wizard step not yet complete say what is missing. Keyed by file and the exact expression; the
// list may only shrink — except where a widened scan (KAN-873) first sees a permission or a refusal on screen.
const NOT_A_HELD_BACK_REQUEST: Record<string, string> = {
  // Moved from NOT_A_HELD_BACK_FORM (KAN-946): the file opens no Modal of its own since the contact
  // picker became the Contacts module's ContactPickerDialog; the exception is the same one.
  'modules/sales/components/deal-workspace/DealWorkspaceContainers.tsx: readOnly': 'a read-only workspace (permission or a closed deal), said by the workspace banner',
  'modules/admin/components/users/UserMembershipsSection.tsx: busy':
    "a request of this section is in flight (grant, end, manager switch): all of them write the user's one version, so each waits for the other",
  'modules/admin/components/settings/SettingHistory.tsx: restoring !== null': "another row's restore is in flight; each row's own is its `loading`",
  'modules/aftersales/components/order-detail/OverviewTab.tsx: !editable || turns.pending':
    'the role may not write the order, or the order is frozen — said by the tooltip on the button (serviceOrder.actions.frozen); or a change of the page is being saved (KAN-1689)',
  'modules/sales/components/SalesDocumentsSection.tsx: documentRefused':
    "the offer refuses a new document — its live contract or (KAN-1034) its cancellation — or the contract does: cancelled (KAN-1047), a legal text that cannot print (KAN-1329), or a figure held in its field or still being saved (KAN-1328; KAN-955, ADR-063); the section says which beneath it (salesDocuments.liveContract / .offerCancelled / .contractCancelled, contractDetail.terms.confirmBlocked, offerWorkspace.continueDisabled.heldFigure, contractDetail.actions.confirmDisabledReasonSaving)",
  'modules/sales/components/deal-workspace/InventoryChangedBanner.tsx: busy || running !== null':
    "the banner's other action or the deal's own save is in flight, or a price edit waits out the 500 ms before its auto-save (KAN-327) — a save about to be sent, which a refresh would race; not a form held back",
  'modules/stock/components/stock-detail/WebsiteListingCard.tsx: conditions.length > 0': "publish to the website: the server's blocking conditions, listed in the card above the button",
  'ui-kit/wizard/Wizard.tsx: nextDisabled': 'the kit passes its prop through; every caller binding it is checked by the first test (`nextDisabled=`)',
}

// KAN-873 — a request button without `loading=` is a request button too: a `type="submit"`, or one
// whose `onClick` reaches a request — `api.…`, `.mutate(`/`.mutateAsync(` or `fetch(` — inline or
// through the functions of the same file it calls (followed a few calls deep: `onClick={grant}` →
// `grant` → `run(…)` → `api.post`). A button that opens a dialog or moves the page sends nothing and
// is not one: the dialog's own submit is held to the dialog rule above.
const SENDS = /\bapi\.\w+\s*[<(]|\.mutate(?:Async)?\(|\bfetch\(/

/** The source of the function named `name` in `source` (`const name = (…) => …`, `function name(…) {…}`), or null. */
function functionBody(source: string, name: string): string | null {
  const declared = new RegExp(`(?:const|let)\\s+${name}\\s*=|function\\s+${name}\\s*\\(`).exec(source)
  if (!declared) return null
  let i = declared.index + declared[0].length
  if (declared[0].startsWith('function')) {
    // Past the parameters (types may carry braces of their own), to the body's brace.
    i = skipBalanced(source, i - 1)
    i = source.indexOf('{', i)
    if (i < 0) return null
  } else {
    // The arrow outside the parameter list: `async (build: (l: L[]) => X) => {…}` skips the typed one.
    let depth = 0
    for (; i < source.length; i++) {
      const c = source[i]
      if (c === '(') depth++
      else if (c === ')') depth--
      else if (depth === 0 && source.startsWith('=>', i)) break
      else if (depth === 0 && (c === '\n' || c === ';')) break
    }
    if (!source.startsWith('=>', i)) {
      // Not an arrow (`const x = useCallback(…)`, `const x = y`): the initialiser's line.
      const end = source.indexOf('\n', declared.index)
      return source.slice(declared.index, end < 0 ? undefined : end)
    }
    i += 2
  }
  while (/\s/.test(source[i] ?? '')) i++
  const open = source[i]
  if (open !== '{' && open !== '(') {
    // An expression body (`run(async () => {…})`): up to the first line end outside brackets.
    let depth = 0
    for (let j = i; j < source.length; j++) {
      const c = source[j]
      if ('({['.includes(c)) depth++
      else if (')}]'.includes(c)) depth--
      if (depth < 0 || (depth === 0 && (c === '\n' || c === ';'))) return source.slice(i, j)
    }
    return source.slice(i)
  }
  const close = open === '{' ? '}' : ')'
  let depth = 0
  for (let j = i; j < source.length; j++) {
    if (source[j] === open) depth++
    else if (source[j] === close && --depth === 0) return source.slice(i, j + 1)
  }
  return source.slice(i)
}

/** The index just past the bracket group opening at `start` (`(`, `{`). */
function skipBalanced(source: string, start: number): number {
  const open = source[start]
  const close = open === '(' ? ')' : '}'
  let depth = 0
  for (let j = start; j < source.length; j++) {
    if (source[j] === open) depth++
    else if (source[j] === close && --depth === 0) return j + 1
  }
  return source.length
}

/** Whether `code` sends a request, directly or through the same file's functions it calls. */
export function reachesRequest(source: string, code: string, depth = 4, seen: Set<string> = new Set()): boolean {
  if (SENDS.test(code)) return true
  if (depth === 0) return false
  for (const [, name] of code.matchAll(/\b([A-Za-z_$][\w$]*)\s*(?:\(|\}|$)/g)) {
    if (seen.has(name)) continue
    seen.add(name)
    const body = functionBody(source, name)
    if (body !== null && reachesRequest(source, body, depth - 1, seen)) return true
  }
  return false
}

/** The `onClick={…}` expression of an opening tag, brace-aware, or ''. */
function onClickOf(tag: string): string {
  const at = tag.search(/\sonClick=\{/)
  if (at < 0) return ''
  let j = tag.indexOf('{', at)
  const open = j
  let depth = 0
  for (; j < tag.length; j++) {
    if (tag[j] === '{') depth++
    else if (tag[j] === '}' && --depth === 0) break
  }
  return tag.slice(open + 1, j)
}

/** Each `<Button …>` (or raw `<button …>`) opening tag's `disabled={…}` expression, brace-aware (arrow functions in
 * `onClick` carry `>`); `loading` says whether the tag carries a `loading=` (a request button). */
function buttonDisabledExpressions(
  source: string,
  tags: RegExp = /<(?:Button|button)\b/g,
): { expression: string; index: number; loading: boolean; request: boolean }[] {
  const found: { expression: string; index: number; loading: boolean; request: boolean }[] = []
  for (const start of source.matchAll(tags)) {
    let depth = 0
    let i = start.index + start[0].length
    for (; i < source.length; i++) {
      const c = source[i]
      if (c === '{') depth++
      else if (c === '}') depth--
      else if (c === '>' && depth === 0) break
    }
    const tag = source.slice(start.index, i)
    const at = tag.search(/\sdisabled=\{/)
    if (at < 0) continue
    let j = tag.indexOf('{', at)
    const open = j
    depth = 0
    for (; j < tag.length; j++) {
      if (tag[j] === '{') depth++
      else if (tag[j] === '}' && --depth === 0) break
    }
    const loading = /\sloading[=\s>]/.test(tag)
    const request = loading || /\stype=["']submit["']/.test(tag) || reachesRequest(source, onClickOf(tag))
    found.push({ expression: tag.slice(open + 1, j).replace(/\s+/g, ' ').trim(), index: start.index, loading, request })
  }
  return found
}

describe('submitDisabled is bound only to a request in flight (KAN-847)', () => {
  it('no production component disables its submit for an incomplete form', () => {
    const offenders: string[] = []
    for (const file of productionTsx(APP_ROOT)) {
      const source = readFileSync(file, 'utf8')
      // The kit's Wizard takes `nextDisabled` for its «Weiter» the way FormDialog takes `submitDisabled`.
      for (const match of source.matchAll(/(submitDisabled|nextDisabled)=\{([^}]*)\}/g)) {
        const expression = match[2].trim()
        if (!IN_FLIGHT.test(expression)) {
          const line = source.slice(0, match.index).split('\n').length
          offenders.push(`${relative(APP_ROOT, file)}:${line} ${match[1]}={${expression}}`)
        }
      }
    }
    expect(offenders).toEqual([])
  })

  it('no dialog holds a Button back for an incomplete, unconfirmed or unchanged form', () => {
    const offenders: string[] = []
    const used = new Set<string>()
    for (const file of [...productionTsx(APP_ROOT), ...productionTsx(KIT_ROOT)]) {
      const source = readFileSync(file, 'utf8')
      if (!/<Modal\b|<FormDialog\b/.test(source)) continue
      for (const { expression, index } of buttonDisabledExpressions(source)) {
        if (IN_FLIGHT.test(expression)) continue
        const key = `${shown(file)}: ${expression}`
        if (key in NOT_A_HELD_BACK_FORM) {
          used.add(key)
          continue
        }
        const line = source.slice(0, index).split('\n').length
        offenders.push(`${shown(file)}:${line} <Button disabled={${expression}}>`)
      }
    }
    expect(offenders).toEqual([])
    // A listed exception that no longer exists is removed from the list.
    expect(Object.keys(NOT_A_HELD_BACK_FORM).filter((k) => !used.has(k))).toEqual([])
  })

  it('no request button (loading=, type="submit" or an onClick that sends) is held back for an incomplete, unchanged or file-less form (KAN-868, KAN-873)', () => {
    const offenders: string[] = []
    const used = new Set<string>()
    for (const file of [...productionTsx(APP_ROOT), ...productionTsx(KIT_ROOT)]) {
      const source = readFileSync(file, 'utf8')
      // A dialog file's Buttons are read by the test above, with its own list.
      if (/<Modal\b|<FormDialog\b/.test(source)) continue
      for (const { expression, index, request } of buttonDisabledExpressions(source, /<Button\b/g)) {
        if (!request || IN_FLIGHT.test(expression)) continue
        const key = `${shown(file)}: ${expression}`
        if (key in NOT_A_HELD_BACK_REQUEST) {
          used.add(key)
          continue
        }
        const line = source.slice(0, index).split('\n').length
        offenders.push(`${shown(file)}:${line} <Button (request) disabled={${expression}}>`)
      }
    }
    expect(offenders).toEqual([])
    // A listed exception that no longer exists is removed from the list.
    expect(Object.keys(NOT_A_HELD_BACK_REQUEST).filter((k) => !used.has(k))).toEqual([])
  })

  it('tells a request button from a plain one', () => {
    const [plain, request] = buttonDisabledExpressions('<Button disabled={!a}>A</Button><Button loading={p} disabled={!b}>B</Button>', /<Button\b/g)
    expect(plain.loading).toBe(false)
    expect(request.loading).toBe(true)
  })

  it('tells a request button without loading= from one that only opens a dialog (KAN-873)', () => {
    const source = [
      'const run = async (action: () => Promise<unknown>) => { await action() }',
      'const grant = () =>',
      '  run(async () => {',
      '    await api.post<Read>(path, body)',
      '  })',
      'function open() { setOpen(true) }',
      '<Button disabled={!target} onClick={() => void grant()}>Grant</Button>',
      '<Button disabled={!target} onClick={grant}>Grant</Button>',
      '<Button disabled={!a} onClick={() => save.mutate(x)}>Save</Button>',
      '<Button type="submit" disabled={!q}>Search</Button>',
      '<Button disabled={!data} onClick={open}>Open</Button>',
      '<Button disabled={!data} onClick={() => setDialog(null)}>Open</Button>',
    ].join('\n')
    expect(buttonDisabledExpressions(source, /<Button\b/g).map((b) => b.request)).toEqual([true, true, true, true, false, false])
  })

  it('reads a Button tag whose onClick carries an arrow', () => {
    const found = buttonDisabledExpressions('<Button onClick={() => go()} disabled={!ready || x.isPending} loading={p}>Go</Button>')
    expect(found.map((f) => f.expression)).toEqual(['!ready || x.isPending'])
  })

  it('recognises an in-flight binding and refuses a form-state one', () => {
    for (const ok of ['submitting', 'create.isPending', 'mutation.isPending', 'saveSubmitting']) {
      expect(IN_FLIGHT.test(ok)).toBe(true)
    }
    for (const bad of ['!complete', "name.trim() === ''", '!confirmed', 'incomplete', 'vin.length !== 17']) {
      expect(IN_FLIGHT.test(bad)).toBe(false)
    }
  })
})
