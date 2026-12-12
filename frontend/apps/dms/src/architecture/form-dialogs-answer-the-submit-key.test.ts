/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1130 — UI/UX Specification § Keyboard: ⌘↵ submits a form. The kit's `FormDialog` answers it
// (KAN-1101); a dialog that keeps its own footer on a bare Mantine `<Modal>` answers it through the
// kit's one helper, `submitShortcut` (`onKeyDown={submitShortcut(submit, inFlight)}` on its content).
// So every `<Modal>…</Modal>` whose body holds a form field must name `submitShortcut`, or be listed
// here with why it is no form with a submit. Keyed by file and the Modal's `title` expression; the
// list may only shrink.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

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

const NOT_A_FORM: Record<string, string> = {
  "components/ConnectionUsageModal.tsx: t('integrationsList.usageModal.title', { name: connection.displayName })":
    'a read: the two dates choose the period the counters below show, live; there is nothing to submit',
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

describe('a form dialog on a bare Modal answers ⌘↵ (KAN-1130)', () => {
  const found: string[] = []
  const listed = new Set<string>()
  for (const file of productionTsx(APP_ROOT)) {
    const source = readFileSync(file, 'utf8')
    for (const { title, body } of modalBlocks(source)) {
      if (!FIELD.test(body) || body.includes('submitShortcut(')) continue
      const key = `${relative(APP_ROOT, file)}: ${title}`
      if (key in NOT_A_FORM) listed.add(key)
      else found.push(key)
    }
  }

  it('every Modal with a form field puts submitShortcut on its content, or is listed with its reason', () => {
    expect(found).toEqual([])
  })

  it('every listed exception still exists (the list only shrinks)', () => {
    expect(Object.keys(NOT_A_FORM).filter((key) => !listed.has(key))).toEqual([])
  })
})
