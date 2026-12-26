/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1207 (UIR-04; ADR-377 (1), ADR-396): every list and every grid in a record's tab is on the
// kit's toolbar line — view tabs, search, «Filter», «Ansicht», refresh — drawn first on the grid's own
// card through `DataGrid`'s `toolbar`. The old controls (ActionBar, ViewsAndFilters, FilterBuilder,
// FilterChips, ColumnConfigPanel) left the kit with this ticket; this keeps a grid from coming back
// without the line. Each `<DataGrid>` in the app must pass `toolbar={…}` with a value, and its file
// must draw the line: render `<GridToolbar>` itself, or take it from a hook that does
// (`TOOLBAR_HOOKS`, each checked to render it). A grid that needs no line is a ruling first (an ADR),
// then an entry here with its reason — none today.
//
// The compiler parses each file, so a comment or a string naming the line does not satisfy it.

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const SKIP_DIR_NAMES = new Set(['node_modules', 'dist', 'build', '.git', 'test'])

/** A hook that draws the line for the grids that call it, by name → its file (relative to src). */
const TOOLBAR_HOOKS: Record<string, string> = {
  useBrowserTabGrid: 'modules/contact/components/contact-detail/useBrowserTabGrid.tsx',
}

/** Grids ruled to have no toolbar line: file (relative to src) → the ADR and reason. Empty: none is. */
const WITHOUT_THE_LINE: Record<string, string> = {}

function productionTsx(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (SKIP_DIR_NAMES.has(entry)) continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) productionTsx(full, out)
    else if (entry.endsWith('.tsx') && !entry.includes('.test.')) out.push(full)
  }
  return out
}

function walk(node: ts.Node, visit: (node: ts.Node) => void): void {
  visit(node)
  ts.forEachChild(node, (child) => walk(child, visit))
}

const jsxTags = (file: ts.SourceFile, name: string): (ts.JsxSelfClosingElement | ts.JsxOpeningElement)[] => {
  const found: (ts.JsxSelfClosingElement | ts.JsxOpeningElement)[] = []
  walk(file, (node) => {
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && node.tagName.getText() === name) found.push(node)
  })
  return found
}

const callsTo = (file: ts.SourceFile, name: string): number => {
  let count = 0
  walk(file, (node) => {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === name) count += 1
  })
  return count
}

/** The problems of one file's grids; empty for a file without a `<DataGrid>`. */
function problems(fileName: string, text: string): string[] {
  const file = ts.createSourceFile(fileName, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const grids = jsxTags(file, 'DataGrid')
  if (grids.length === 0) return []
  const out: string[] = []
  const drawsTheLine = jsxTags(file, 'GridToolbar').length > 0 || Object.keys(TOOLBAR_HOOKS).some((hook) => callsTo(file, hook) > 0)
  if (!drawsTheLine) out.push(`${fileName} renders a DataGrid but draws no GridToolbar`)
  for (const grid of grids) {
    const line = file.getLineAndCharacterOfPosition(grid.getStart()).line + 1
    const toolbar = grid.attributes.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText() === 'toolbar')
    const spread = grid.attributes.properties.some((p) => ts.isJsxSpreadAttribute(p))
    const value = toolbar?.initializer && ts.isJsxExpression(toolbar.initializer) ? toolbar.initializer.expression : undefined
    if (!toolbar) out.push(`${fileName}:${line} — <DataGrid> gets no toolbar${spread ? ' (a spread is not read)' : ''}`)
    else if (!value || ['undefined', 'null', 'false'].includes(value.getText()))
      out.push(`${fileName}:${line} — <DataGrid> toolbar={${value?.getText() ?? ''}} draws no line`)
  }
  return out
}

describe('every grid is on the toolbar line (KAN-1207, ADR-377 (1))', () => {
  it('every DataGrid in apps/dms/src is handed the toolbar line', () => {
    const files = productionTsx(SRC_ROOT)
    const withGrid = files.filter((file) => /<DataGrid\b/.test(readFileSync(file, 'utf8')))
    // An empty walk would pass vacuously: every list and record-tab grid is one of these.
    expect(withGrid.length).toBeGreaterThanOrEqual(25)
    const offenders = withGrid
      .filter((file) => !(relative(SRC_ROOT, file) in WITHOUT_THE_LINE))
      .flatMap((file) => problems(relative(SRC_ROOT, file), readFileSync(file, 'utf8')))
    expect(offenders).toEqual([])
  })

  it('each hook that draws the line for its grids renders GridToolbar', () => {
    for (const [hook, path] of Object.entries(TOOLBAR_HOOKS)) {
      const text = readFileSync(join(SRC_ROOT, path), 'utf8')
      const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
      expect(text, hook).toContain(`export function ${hook}`)
      expect(jsxTags(file, 'GridToolbar').length, `${hook} renders GridToolbar`).toBeGreaterThan(0)
    }
  })

  it('names no file that is gone or now has the line', () => {
    for (const [path, reason] of Object.entries(WITHOUT_THE_LINE)) {
      expect(reason.trim(), path).not.toBe('')
      expect(problems(path, readFileSync(join(SRC_ROOT, path), 'utf8')), path).not.toEqual([])
    }
  })

  it('matches the shapes it exists to stop', () => {
    const toolbar = '<GridToolbar views={v} activeViewId={null} onSelectView={f} density={d} onDensityChange={f} onRefresh={f} labels={l} />'
    expect(problems('p.tsx', `const p = <DataGrid rows={r} toolbar={${toolbar}} />`)).toEqual([])
    expect(problems('p.tsx', `const line = ${toolbar}\nconst p = <DataGrid rows={r} toolbar={line} />`)).toEqual([])
    expect(problems('p.tsx', 'const g = useBrowserTabGrid(x)\nconst p = <DataGrid rows={r} toolbar={g.toolbar({ count: 1 })} />')).toEqual([])
    // A grid with no line at all — the list built on the old controls, or on none.
    expect(problems('p.tsx', 'const p = <><ActionBar /><DataGrid rows={r} /></>')).toEqual([
      'p.tsx renders a DataGrid but draws no GridToolbar',
      'p.tsx:1 — <DataGrid> gets no toolbar',
    ])
    // The line drawn beside the grid, not on its card.
    expect(problems('p.tsx', `const p = <>${toolbar}<DataGrid rows={r} /></>`)).toEqual(['p.tsx:1 — <DataGrid> gets no toolbar'])
    // A toolbar prop that draws nothing, or a second grid without one.
    expect(problems('p.tsx', `const line = ${toolbar}\nconst p = <DataGrid rows={r} toolbar={undefined} />`)).toEqual([
      'p.tsx:2 — <DataGrid> toolbar={undefined} draws no line',
    ])
    expect(problems('p.tsx', `const p = <><DataGrid rows={r} toolbar={${toolbar}} /><DataGrid rows={s} /></>`)).toEqual([
      'p.tsx:1 — <DataGrid> gets no toolbar',
    ])
    expect(problems('p.tsx', 'const p = <DataGrid {...props} />')).toEqual([
      'p.tsx renders a DataGrid but draws no GridToolbar',
      'p.tsx:1 — <DataGrid> gets no toolbar (a spread is not read)',
    ])
    // A comment naming the line is not the line.
    expect(problems('p.tsx', '// <GridToolbar />\nconst p = <DataGrid rows={r} toolbar={line} />')).toEqual([
      'p.tsx renders a DataGrid but draws no GridToolbar',
    ])
    // A file without a grid is not this rule's business.
    expect(problems('p.tsx', 'const p = <ActionBar />')).toEqual([])
  })
})
