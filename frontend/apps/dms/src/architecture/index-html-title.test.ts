import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// KAN-924 — before the app paints, the browser tab reads «Nexotec», never the
// scaffold's «frontend»; once it has, the shells name the screen too
// (`shared/documentTitle.ts`).
describe('index.html', () => {
  it('starts the tab title as «Nexotec»', () => {
    const html = readFileSync(join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'index.html'), 'utf-8')
    expect(html).toMatch(/<title>Nexotec<\/title>/)
  })
})
