import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, it } from 'vitest'

// KAN-910: the German menu is «Verwaltung». Two texts still sent the user to an «Administration»
// that no German screen shows. «Ihre Administration», the people, is not the menu and stays.

const GERMAN = join(dirname(fileURLToPath(import.meta.url)), 'locales', 'de')

it('no German text calls the menu «Verwaltung» «Administration»', () => {
  const menu = (JSON.parse(readFileSync(join(GERMAN, 'shell.json'), 'utf8')) as { nav: { administration: string } }).nav.administration
  expect(menu).toBe('Verwaltung')
  const wrong = readdirSync(GERMAN).flatMap((file) =>
    readFileSync(join(GERMAN, file), 'utf8')
      .split('\n')
      .filter((line) => /(?<!Ihre )\bAdministration\b/.test(line))
      .map((line) => `${file}: ${line.trim()}`),
  )
  expect(wrong).toEqual([])
})
