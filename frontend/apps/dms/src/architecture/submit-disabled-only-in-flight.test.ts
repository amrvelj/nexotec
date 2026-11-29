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

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

const IN_FLIGHT = /^!?\(?[\w.]*(?:[Pp]ending|[Ss]ubmitting)\)?$/

describe('submitDisabled is bound only to a request in flight (KAN-847)', () => {
  it('no production component disables its submit for an incomplete form', () => {
    const offenders: string[] = []
    for (const file of productionTsx(APP_ROOT)) {
      const source = readFileSync(file, 'utf8')
      for (const match of source.matchAll(/submitDisabled=\{([^}]*)\}/g)) {
        const expression = match[1].trim()
        if (!IN_FLIGHT.test(expression)) {
          const line = source.slice(0, match.index).split('\n').length
          offenders.push(`${relative(APP_ROOT, file)}:${line} submitDisabled={${expression}}`)
        }
      }
    }
    expect(offenders).toEqual([])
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
