/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

// KAN-1145 — UI/UX Specification § Keyboard: Esc in a grid row first clears the grid's selection,
// then closes (KAN-1101). The kit's DataGrid keeps that chain by marking the row and its controls
// `data-mantine-stop-propagation` while it holds a selection; Mantine's Modal (and Drawer, the same
// `use-modal` code) reads that flag on the key event's own target only, so an app control inside a
// row inside such a dialog would close the dialog on the first Esc and lose the selection. On
// 2026-12-13 no dialog holds a DataGrid — every grid is on a page or in the kit's Overlay layer —
// so the fault cannot occur. This test keeps it that way: a `<Modal>`, `<FormDialog>` (a Modal) or
// `<Drawer>` block that renders a DataGrid — written in the block, or through any chain of
// components, matched by name — fails here. Needing one is the trigger to give the kit one way to
// keep the chain inside a dialog (KAN-1145's second criterion), not an entry in an allow-list.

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
const RENDERED = /<([A-Z]\w*)\b/g

function dialogBlocks(source: string): { line: number; body: string }[] {
  const blocks: { line: number; body: string }[] = []
  for (const match of source.matchAll(/<(Modal|FormDialog|Drawer)\b/g)) {
    const start = match.index ?? 0
    const end = source.indexOf(`</${match[1]}>`, start)
    blocks.push({ line: source.slice(0, start).split('\n').length, body: source.slice(start, end === -1 ? undefined : end) })
  }
  return blocks
}

// The components a file declares (`function X`, `const X =`), capitalised.
function declaredComponents(source: string): string[] {
  return [...source.matchAll(/(?:function|const)\s+([A-Z]\w*)\b/g)].map((m) => m[1])
}

const rendersAHolder = (body: string, holders: Set<string>) =>
  GRID.test(body) || [...body.matchAll(RENDERED)].some((m) => holders.has(m[1]))

/** Every component that renders a DataGrid at any depth, by name: those declared in a file that
 * renders `<DataGrid`, then those declared in a file that renders one of them, until nothing new
 * is found. By name, not by import, so a barrel (`modules/<x>/index.ts`) or a deeper level cannot
 * hide one; a name shared by two components only makes the scan stricter. */
function gridHolders(sources: Map<string, string>): Set<string> {
  const holders = new Set<string>()
  let grew = true
  while (grew) {
    grew = false
    for (const source of sources.values()) {
      if (!rendersAHolder(source, holders)) continue
      for (const name of declaredComponents(source)) {
        if (!holders.has(name)) {
          holders.add(name)
          grew = true
        }
      }
    }
  }
  return holders
}

describe('no dialog on a Modal holds a DataGrid (KAN-1145)', () => {
  it('every DataGrid is on a page or in the Overlay layer, never inside a Modal, FormDialog or Drawer', () => {
    const sources = new Map<string, string>()
    for (const file of [...productionTsx(APP_ROOT), ...productionTsx(KIT_ROOT)]) sources.set(file, readFileSync(file, 'utf8'))
    const holders = gridHolders(sources)
    const offenders: string[] = []
    let dialogs = 0
    for (const [file, source] of sources) {
      for (const { line, body } of dialogBlocks(source)) {
        dialogs += 1
        if (rendersAHolder(body, holders)) offenders.push(`${shown(file)}:${line}`)
      }
    }
    expect(holders.has('ContactDetailContent')).toBe(true) // its grids sit a level or two below it
    expect(dialogs).toBeGreaterThan(20) // the scan reaches the dialogs at all
    expect(offenders).toEqual([])
  })

  it('the scan sees a grid in a dialog body, and through components at any depth', () => {
    const none = new Set<string>()
    const inline = '<Modal opened title={t("x")}>\n<DataGrid<Row> rows={rows} />\n</Modal>'
    expect(dialogBlocks(inline).some(({ body }) => rendersAHolder(body, none))).toBe(true)
    const kit = '<FormDialog opened title={t("x")}>\n<DataGrid rows={rows} />\n</FormDialog>'
    expect(dialogBlocks(kit).some(({ body }) => rendersAHolder(body, none))).toBe(true)
    const outside = '<DataGrid rows={rows} />\n<Modal opened title={t("x")}>\n<Text />\n</Modal>'
    expect(dialogBlocks(outside).some(({ body }) => rendersAHolder(body, none))).toBe(false)
    // Two levels down, through components of other files: Panel renders Tab, Tab renders the grid.
    const holders = gridHolders(
      new Map([
        ['tab.tsx', 'export function Tab() { return <DataGrid rows={[]} /> }'],
        ['panel.tsx', 'export function Panel() { return <Tab /> }'],
      ]),
    )
    const drawer = '<Drawer opened>\n<Panel />\n</Drawer>'
    expect(dialogBlocks(drawer).some(({ body }) => rendersAHolder(body, holders))).toBe(true)
  })
})
