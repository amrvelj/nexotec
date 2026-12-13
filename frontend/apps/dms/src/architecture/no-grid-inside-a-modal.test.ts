/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1145 — UI/UX Specification § Keyboard: Esc in a grid row first clears the grid's selection,
// then closes (KAN-1101). The kit's DataGrid keeps that chain by marking the row and its controls
// `data-mantine-stop-propagation` while it holds a selection; Mantine's Modal reads that flag on
// the key event's own target only, so an app control inside a row inside a dialog on a Modal (bare,
// or the kit's FormDialog, which is one) would close the dialog on the first Esc and lose the
// selection. On 2026-12-13 no dialog holds a DataGrid — every grid is on a page or in the kit's
// Overlay layer — so the fault cannot occur. This test keeps it that way: a `<Modal>` or
// `<FormDialog>` block that renders a DataGrid — written in the block, or in a component the block
// renders from a file of its own (one level, relative imports) — fails here. Needing one is the
// trigger to give the kit one way to keep the chain inside a dialog (KAN-1145's second criterion),
// not an entry in an allow-list.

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

const GRID = /<DataGrid\b/

function dialogBlocks(source: string): { line: number; body: string }[] {
  const blocks: { line: number; body: string }[] = []
  for (const match of source.matchAll(/<(Modal|FormDialog)\b/g)) {
    const start = match.index ?? 0
    const end = source.indexOf(`</${match[1]}>`, start)
    blocks.push({ line: source.slice(0, start).split('\n').length, body: source.slice(start, end === -1 ? undefined : end) })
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
      try {
        sources.push(readFileSync(join(dirname(file), candidate), 'utf8'))
        break
      } catch {
        // not this spelling
      }
    }
  }
  return sources
}

describe('no dialog on a Modal holds a DataGrid (KAN-1145)', () => {
  it('every DataGrid is on a page or in the Overlay layer, never inside a Modal or FormDialog', () => {
    const offenders: string[] = []
    let dialogs = 0
    for (const file of [...productionTsx(APP_ROOT), ...productionTsx(KIT_ROOT)]) {
      const source = readFileSync(file, 'utf8')
      for (const { line, body } of dialogBlocks(source)) {
        dialogs += 1
        if (GRID.test(body) || childSources(file, source, body).some((child) => GRID.test(child))) {
          offenders.push(`${shown(file)}:${line}`)
        }
      }
    }
    expect(dialogs).toBeGreaterThan(20) // the scan reaches the dialogs at all
    expect(offenders).toEqual([])
  })

  it('the scan sees a grid in a dialog body and in a component the dialog renders', () => {
    const inline = '<Modal opened title={t("x")}>\n<DataGrid<Row> rows={rows} />\n</Modal>'
    expect(dialogBlocks(inline).some(({ body }) => GRID.test(body))).toBe(true)
    const kit = '<FormDialog opened title={t("x")}>\n<DataGrid rows={rows} />\n</FormDialog>'
    expect(dialogBlocks(kit).some(({ body }) => GRID.test(body))).toBe(true)
    const outside = '<DataGrid rows={rows} />\n<Modal opened title={t("x")}>\n<Text />\n</Modal>'
    expect(dialogBlocks(outside).some(({ body }) => GRID.test(body))).toBe(false)
  })
})
