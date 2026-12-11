/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1114: setup.ts loads the texts (German whole, English as the fallback) for
// a render test only. A node-environment test that imports the i18n runtime and
// reads a text without them fails, often as an unhandled rejection after the test
// has passed (`fetchTextsWith() has not been called yet`), which fails the run
// but names no test. So a node test that imports the runtime (`i18n`, `../i18n`,
// `../i18n/index`, `./index` inside src/i18n) imports `test/texts` too, or is
// listed below as reading no text — and one listed reads none: a function that
// wants a `t` gets a stub.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')

/** Node tests that import the i18n runtime and read no text, each with what it takes from it. */
const READS_NO_TEXT: Record<string, string> = {
  'architecture/chunk-groups.test.ts': 'SUPPORTED_LANGUAGES and the bundle loaders, read as build facts',
}

const RUNTIME_IMPORT = /^import\s+(?:[\w{}\s,*]+\s+from\s+)?['"](?:\.\.\/)*(?:i18n(?:\/index)?|\.\/index)['"]/m
const LOADS_TEXTS = /^import\s+['"](?:\.\.\/)+test\/texts['"]/m

function nodeTestFiles(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) out.push(...nodeTestFiles(path))
    else if (/\.test\.tsx?$/.test(name) && !readFileSync(path, 'utf8').includes('@vitest-environment jsdom')) out.push(path)
  }
  return out
}

describe('a node test that reads texts loads them (KAN-1114)', () => {
  it('reads an import of the runtime, and the opt-in', () => {
    expect(RUNTIME_IMPORT.test("import i18n from '../i18n'\n")).toBe(true)
    expect(RUNTIME_IMPORT.test("import i18n from '../../../i18n'\n")).toBe(true)
    expect(RUNTIME_IMPORT.test("import i18n from './index'\n")).toBe(true)
    expect(RUNTIME_IMPORT.test("import i18n from '../i18n/index'\n")).toBe(true)
    expect(RUNTIME_IMPORT.test("import { SUPPORTED_LANGUAGES } from '../i18n'\n")).toBe(true)
    expect(RUNTIME_IMPORT.test("import de from '../../i18n/locales/de'\n")).toBe(false)
    expect(RUNTIME_IMPORT.test("import type { TFunction } from 'i18next'\n")).toBe(false)
    expect(LOADS_TEXTS.test("import '../test/texts' // why\n")).toBe(true)
  })

  it('every node test importing the i18n runtime loads the texts or is listed as reading none', () => {
    const missing = nodeTestFiles(SRC)
      .map((file) => relative(SRC, file).split('\\').join('/'))
      .filter((file) => {
        const source = readFileSync(join(SRC, file), 'utf8')
        return RUNTIME_IMPORT.test(source) && !LOADS_TEXTS.test(source) && !(file in READS_NO_TEXT)
      })
    expect(missing).toEqual([])
  })

  it('lists only files that exist and import the runtime without loading the texts', () => {
    for (const file of Object.keys(READS_NO_TEXT)) {
      const source = readFileSync(join(SRC, file), 'utf8')
      expect(RUNTIME_IMPORT.test(source), file).toBe(true)
      expect(LOADS_TEXTS.test(source), file).toBe(false)
    }
  })
})
