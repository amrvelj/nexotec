/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1101 — UI/UX Specification § Keyboard: an open popup closes first, then Esc runs clear
// search → clear selection → close dialog. The kit's ActionBar clears a typed search on the first Esc and, given the
// grid's `selection`, clears the selection on the next one. A screen whose DataGrid selects rows
// and which renders an ActionBar must hand the bar that selection, or the second Esc goes past it.
// The toolbar line that replaces the bar (GridToolbar, KAN-1204) runs the same chain and is held
// to the same.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

// The opening tag of each JSX element named `name`, up to its first unnested `>`.
function openingTags(source: string, name: string): string[] {
  const tags: string[] = []
  for (const match of source.matchAll(new RegExp(`<${name}\\b`, 'g'))) {
    let depth = 0
    let end = (match.index ?? 0) + name.length + 1
    // A type argument (`<DataGrid<Row>`) is part of the name, not the tag's end.
    if (source[end] === '<') end = source.indexOf('>', end) + 1
    for (; end < source.length; end += 1) {
      const c = source[end]
      if (c === '{') depth += 1
      else if (c === '}') depth -= 1
      else if (c === '>' && depth === 0 && source[end - 1] !== '=') break
    }
    tags.push(source.slice(match.index, end))
  }
  return tags
}

describe('a screen whose grid selects rows hands the selection to its action bar (KAN-1101)', () => {
  it('every ActionBar or GridToolbar beside a selecting DataGrid passes `selection`', () => {
    const missing: string[] = []
    let selecting = 0
    for (const file of productionTsx(APP_ROOT)) {
      const source = readFileSync(file, 'utf8')
      if (!openingTags(source, 'DataGrid').some((tag) => /\bselection=\{/.test(tag))) continue
      selecting += 1
      for (const bar of [...openingTags(source, 'ActionBar'), ...openingTags(source, 'GridToolbar')]) {
        if (!/\bselection=\{/.test(bar)) missing.push(relative(APP_ROOT, file))
      }
    }
    expect(selecting).toBeGreaterThan(0) // the scan finds the selecting grids at all
    expect(missing).toEqual([])
  })
})
