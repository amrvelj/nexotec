/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1181 (F6): «Aktuelle Ansicht speichern als …» saved a view, and the trigger kept «Alle …»
// with the new view unticked: each grid keeps its own applied view id, and its save handler never
// set it. `useSavedViews().saveView` returns the new view's id; every grid that keeps an applied
// view applies what it saved. A grid's render test shows the behaviour once (SuppliersListPage);
// this file holds every other grid that keeps an applied view id (`setAppliedViewId`) to it, a new one
// included. A grid with no applied-view state (IntegrationPlatformView) is outside it.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

describe('a saved view is applied the moment it is saved (KAN-1181)', () => {
  const grids = productionTsx(APP_ROOT).filter((file) => /setAppliedViewId/.test(readFileSync(file, 'utf8')))

  it('finds the grids that keep an applied view', () => {
    expect(grids.length).toBeGreaterThanOrEqual(13)
  })

  it.each(grids.map((file) => [relative(APP_ROOT, file), file]))('%s applies the view its save returns', (_shown, file) => {
    const source = readFileSync(file, 'utf8')
    const saves = source.match(/\bsaveView\(/g) ?? []
    const applied = source.match(/setAppliedViewId\(\s*savedViews\.saveView\(/g) ?? []
    expect(saves.length).toBeGreaterThan(0)
    expect(applied.length).toBe(saves.length)
  })
})
