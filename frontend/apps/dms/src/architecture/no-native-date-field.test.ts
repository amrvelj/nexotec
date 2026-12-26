/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1045: a native `<input type="date">`, `type="time"` or `type="datetime-local"` is drawn by the
// browser in the browser's own language («12/25/2026», «08:08 PM»), whatever the app is set to, and
// no attribute changes that. Every such field is `DateField` or `TimeField` from
// `src/shared/DateField.tsx` (the kit's `DateInput` and `TimeInput`), which read dd.MM.yyyy and
// HH:mm everywhere and take and give the same strings, `YYYY-MM-DD` and `HH:mm`:
//
//   <TextInput type="date" value={day} onChange={(e) => setDay(e.currentTarget.value)} … />
//   <DateField             value={day} onChange={setDay} … />
//
// A form with a footer of its own also asks the kit's `focusRefusedEntry(form)` before it saves.
// There is no exception list: a field that needs something else gets it in the kit.

const APP_SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const REPO_FRONTEND = join(APP_SRC, '..', '..', '..')
const KIT_SRC = join(REPO_FRONTEND, 'packages', 'ui-kit', 'src')
/** The one file that may load the calendar library, itself loaded only when a calendar opens. */
const CALENDAR = join(KIT_SRC, 'components', 'DateCalendar.tsx')

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collectFiles(full, out)
    else if (/\.tsx?$/.test(entry) && !entry.includes('.test.') && entry !== 'schema.d.ts') out.push(full)
  }
  return out
}

const withoutComments = (source: string) => source.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|\s)\/\/.*$/gm, '$1')

const KIND = '(?:date|time|datetime-local|month|week)'
/** `type="date"`, `type={'date'}`, `type={isDay ? 'date' : 'text'}`. A filter field's `type: 'date'`
 * is data, not an input. */
const NATIVE = [new RegExp(`\\btype=["']${KIND}["']`), new RegExp(`\\btype=\\{[^{}]*["'\`]${KIND}["'\`][^{}]*\\}`)]
const hasNativeField = (source: string) => NATIVE.some((pattern) => pattern.test(withoutComments(source)))
const loadsCalendarLibrary = (source: string) => /(?:from|import)\s*\(?\s*['"](?:@mantine\/dates|dayjs)(?:\/[^'"]*)?['"]/.test(withoutComments(source))

const files = [...collectFiles(APP_SRC), ...collectFiles(KIT_SRC)]
const offenders = (test: (source: string) => boolean) =>
  files.filter((file) => test(readFileSync(file, 'utf8'))).map((file) => relative(REPO_FRONTEND, file))

describe('dates and times are entered in the kit’s fields (KAN-1045)', () => {
  it('reads the source it is about', () => {
    expect(files.length).toBeGreaterThan(400)
  })

  it.each([
    ['<TextInput type="date" label="x" />', true],
    ["<input type='time' />", true],
    ['<TextInput\n  type="datetime-local"\n/>', true],
    ["<TextInput type={'date'} />", true],
    ["<TextInput type={isDay ? 'date' : 'text'} />", true],
    ['<TextInput type="number" />', false],
    ["{ id: 'createdAt', type: 'date' }", false],
    ['// <TextInput type="date" />', false],
    ['/** `type="time"` */', false],
  ])('tells a native field from the rest: %s', (source, native) => {
    expect(hasNativeField(source)).toBe(native)
  })

  it('no screen and no kit component has a native date or time field', () => {
    expect(offenders(hasNativeField)).toEqual([])
  })

  it('the calendar library is imported by the kit’s calendar and by nothing else', () => {
    // Its own inputs are not ours: its `TimeInput` is the native field. And an import anywhere else
    // would carry it into a screen's first download.
    expect(offenders(loadsCalendarLibrary)).toEqual([relative(REPO_FRONTEND, CALENDAR)])
  })
})
