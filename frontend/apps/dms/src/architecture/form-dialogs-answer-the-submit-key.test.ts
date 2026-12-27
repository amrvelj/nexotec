/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1130 — UI/UX Specification § Keyboard: ⌘↵ submits a form. The kit's `FormDialog` and `Wizard`
// answer it (KAN-1101, KAN-1130); a dialog that keeps its own footer on a bare Mantine `<Modal>`
// answers it through the kit's one helper, `submitShortcut`
// (`onKeyDown={submitShortcut(submit, inFlight)}` on its content). So every `<Modal>…</Modal>`, in
// the app and in the kit, whose body holds a form field — written in the block, or in a component
// the block renders from a file of its own (one level, relative imports) — must name
// `submitShortcut` or render a `FormDialog` or `Wizard` there, or be listed here with why it is no
// form with a submit. Keyed by file and the Modal's `title` expression; the list may only shrink.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const KIT_ROOT = join(APP_ROOT, '../../../packages/ui-kit/src')
const shown = (file: string) => (file.startsWith(KIT_ROOT) ? `ui-kit/${relative(KIT_ROOT, file)}` : relative(APP_ROOT, file))

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

// A field a user fills in before pressing a dialog's submit (Mantine's and the kit's).
const FIELD =
  /<(TextInput|Textarea|CounterTextarea|NumberInput|ChfInput|Select|MultiSelect|Checkbox|DateInput|DatePickerInput|Radio|PasswordInput|SegmentedControl|Switch|Autocomplete|TimeInput|PhoneInput)\b/
// What answers ⌘↵ for the block: the helper itself, or a kit component that uses it.
const ANSWERS = /submitShortcut\(|<FormDialog\b|<Wizard\b/

const NOT_A_FORM: Record<string, string> = {
  "modules/admin/components/ConnectionUsageModal.tsx: t('integrationsList.usageModal.title', { name: connection.displayName })":
    'a read: the two dates choose the period the counters below show, live; there is nothing to submit',
  "modules/admin/pages/IntegrationDealerView.tsx: t('integrationsList.deliveryReports.title', { provider: provider.displayName })":
    'a hand-over: MetaWebhookSetup shows read-only values to copy into Meta; «Fertig» only closes the dialog',
}

function modalBlocks(source: string): { title: string; body: string }[] {
  const blocks: { title: string; body: string }[] = []
  for (const match of source.matchAll(/<Modal\b/g)) {
    const start = match.index ?? 0
    const end = source.indexOf('</Modal>', start)
    const body = source.slice(start, end === -1 ? undefined : end)
    const title = /\btitle=\{([^\n]*?)\}\s*(?:centered|size=|closeButtonProps=|>|\n)/.exec(body)?.[1]?.trim() ?? '?'
    blocks.push({ title, body })
  }
  return blocks
}

// The sources of the components a block renders that the file imports from a relative path.
function childSources(file: string, source: string, body: string): string[] {
  const rendered = new Set([...body.matchAll(/<([A-Z]\w+)\b/g)].map((m) => m[1]))
  const sources: string[] = []
  for (const imp of source.matchAll(/import\s*\{([^}]*)\}\s*from\s*'(\.[^']+)'/g)) {
    const names = imp[1].split(',').map((n) => n.trim().replace(/^type\s+/, ''))
    if (!names.some((n) => rendered.has(n))) continue
    for (const candidate of [`${imp[2]}.tsx`, `${imp[2]}/index.tsx`]) {
      const path = join(dirname(file), candidate)
      try {
        sources.push(readFileSync(path, 'utf8'))
        break
      } catch {
        // not this spelling
      }
    }
  }
  return sources
}

describe('a form dialog on a bare Modal answers ⌘↵ (KAN-1130)', () => {
  const found: string[] = []
  const listed = new Set<string>()
  for (const file of [...productionTsx(APP_ROOT), ...productionTsx(KIT_ROOT)]) {
    const source = readFileSync(file, 'utf8')
    for (const { title, body } of modalBlocks(source)) {
      const children = childSources(file, source, body)
      const isForm = FIELD.test(body) || children.some((child) => FIELD.test(child) || /<Wizard\b/.test(child))
      const answers = ANSWERS.test(body) || children.some((child) => ANSWERS.test(child))
      if (!isForm || answers) continue
      const key = `${shown(file)}: ${title}`
      if (key in NOT_A_FORM) listed.add(key)
      else found.push(key)
    }
  }

  it('every Modal with a form field puts submitShortcut on its content, or is listed with its reason', () => {
    expect(found).toEqual([])
  })

  it('the kit components trusted to answer for a block, FormDialog and Wizard, do answer', () => {
    for (const file of ['components/FormDialog.tsx', 'wizard/Wizard.tsx']) {
      expect(readFileSync(join(KIT_ROOT, file), 'utf8'), file).toMatch(/submitShortcut\(/)
    }
  })

  it('every listed exception still exists (the list only shrinks)', () => {
    expect(Object.keys(NOT_A_FORM).filter((key) => !listed.has(key))).toEqual([])
  })
})
