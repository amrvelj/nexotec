import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// KAN-984: `catalogueBrowse.mode.tooltip` was translated in four languages
// while no screen showed it, and its text went stale when «Nur aktuelle
// Modelle» (KAN-932) took over what the mode used to decide. Every key of the
// catalogue's mode switch has a screen that reads it, by its literal name.

const SRC = join(__dirname, '..', '..')
const LOCALES = join(SRC, 'i18n', 'locales')

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' || name === 'i18n' ? [] : sourceFiles(path)
    if (!/\.tsx?$/.test(name) || /\.test\.tsx?$/.test(name) || name.endsWith('.d.ts')) return []
    return [path]
  })
}

const SOURCE = sourceFiles(SRC)
  .map((path) => readFileSync(path, 'utf8'))
  .join('\n')

describe('catalogueBrowse.mode keys', () => {
  for (const language of ['de', 'fr', 'it', 'en']) {
    it(`every mode key in ${language} is read by a screen`, () => {
      const bundle = JSON.parse(readFileSync(join(LOCALES, language, 'catalogueBrowse.json'), 'utf8')) as {
        mode: Record<string, string>
      }
      const unread = Object.keys(bundle.mode).filter((key) => !SOURCE.includes(`'catalogueBrowse.mode.${key}'`))
      expect(unread).toEqual([])
    })
  }
})
