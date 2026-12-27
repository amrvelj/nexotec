/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1110 (follow-up of KAN-1107): react-router's `setSearchParams` builds on
// the params of the last render, so a second write in the same handler (a
// saved view's sort, then its filters; a tab, then a dialog) drops the first.
// Every screen writes its URL (ADR-056) through `shared/useSearchParamsPatch`,
// whose writes compose. A screen may still *read* `useSearchParams()`; it may
// not take its setter — under any name, elided or not, through a generic
// call, an aliased import or a namespace import of react-router.

const SRC = join(dirname(fileURLToPath(import.meta.url)), '..')
const SCANNED = ['modules', 'shared']
/** The one writer, which holds the setter for every screen. */
const THE_WRITER = 'shared/useSearchParamsPatch.ts'
const ROUTER = new Set(['react-router-dom', 'react-router'])

// Two writers that are not patches, by design:
// - TranslationsPage replaces the whole URL: choosing another translation
//   source drops the previous source's own filters (its comment).
// - PlannerDayPage pushes a history entry per day or location (`go`), so Back
//   steps through the days looked at; the patch hook only replaces. It writes
//   once per handler.
const ALLOWED = new Set(['modules/admin/pages/TranslationsPage.tsx', 'modules/planning/pages/PlannerDayPage.tsx'])

/** The ways a file can call react-router's `useSearchParams`: its local names, and its namespace imports. */
function routerNames(file: ts.SourceFile): { hooks: Set<string>; namespaces: Set<string> } {
  const hooks = new Set<string>()
  const namespaces = new Set<string>()
  for (const statement of file.statements) {
    if (!ts.isImportDeclaration(statement) || !ts.isStringLiteral(statement.moduleSpecifier)) continue
    if (!ROUTER.has(statement.moduleSpecifier.text)) continue
    const bindings = statement.importClause?.namedBindings
    if (!bindings) continue
    if (ts.isNamespaceImport(bindings)) namespaces.add(bindings.name.text)
    else for (const element of bindings.elements) if ((element.propertyName ?? element.name).text === 'useSearchParams') hooks.add(element.name.text)
  }
  return { hooks, namespaces }
}

/** Whether `expr` calls react-router's `useSearchParams` (by a local name or through a namespace). */
function isRouterHookCall(expr: ts.Expression, names: ReturnType<typeof routerNames>): boolean {
  let e = expr
  while (ts.isParenthesizedExpression(e) || ts.isAsExpression(e) || ts.isNonNullExpression(e)) e = e.expression
  if (!ts.isCallExpression(e)) return false
  const callee = e.expression
  if (ts.isIdentifier(callee)) return names.hooks.has(callee.text)
  return ts.isPropertyAccessExpression(callee) && ts.isIdentifier(callee.expression) && names.namespaces.has(callee.expression.text) && callee.name.text === 'useSearchParams'
}

/** Every place in `text` that takes the setter (element 1) of react-router's `useSearchParams()`. */
export function setterTakings(text: string, path = 'x.tsx'): string[] {
  const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const names = routerNames(file)
  const found: string[] = []
  const visit = (node: ts.Node) => {
    if (ts.isVariableDeclaration(node) && node.initializer && isRouterHookCall(node.initializer, names)) {
      // `const [p, set] = …`, `const [, set] = …`, `const { 1: set } = …`, or the tuple kept whole (`const sp = …`, then `sp[1]`).
      if (ts.isArrayBindingPattern(node.name)) {
        const second = node.name.elements[1]
        if (second && !ts.isOmittedExpression(second)) found.push(second.getText(file))
      } else if (ts.isObjectBindingPattern(node.name)) {
        if (node.name.elements.some((el) => (el.propertyName ?? el.name).getText(file) === '1')) found.push(node.name.getText(file))
      } else if (ts.isIdentifier(node.name)) {
        found.push(`${node.name.text} (the whole tuple)`)
      }
    }
    // `useSearchParams()[1]`
    if (ts.isElementAccessExpression(node) && isRouterHookCall(node.expression, names)) found.push(node.getText(file))
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

function collect(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collect(full, out)
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(full)
  }
  return out
}

describe('URL writes compose (KAN-1110)', () => {
  it('no screen takes the setter of useSearchParams: it writes through useSearchParamsPatch', () => {
    const offenders = SCANNED.flatMap((dir) => collect(join(SRC, dir)))
      .map((file) => relative(SRC, file).split('\\').join('/'))
      .filter((file) => file !== THE_WRITER && !ALLOWED.has(file))
      .filter((file) => setterTakings(readFileSync(join(SRC, file), 'utf8'), file).length > 0)
    expect(offenders).toEqual([])
  })

  it('catches the setter under every spelling, and nothing that only reads', () => {
    const named = "import { useSearchParams } from 'react-router-dom'\n"
    expect(setterTakings(`${named}const [searchParams, setSearchParams] = useSearchParams()`)).toHaveLength(1)
    expect(setterTakings(`${named}const [, setParams] = useSearchParams()`)).toEqual(['setParams'])
    expect(setterTakings(`${named}const [p, set] = useSearchParams<Record<string, string>>()`)).toEqual(['set'])
    expect(setterTakings(`${named}const tuple = useSearchParams(); tuple[1](x)`)).toHaveLength(1)
    expect(setterTakings(`${named}useSearchParams()[1](x)`)).toHaveLength(1)
    expect(setterTakings("import { useSearchParams as useQ } from 'react-router'\nconst [p, s] = useQ()")).toEqual(['s'])
    expect(setterTakings("import * as RR from 'react-router-dom'\nconst [p, s] = RR.useSearchParams()")).toEqual(['s'])
    expect(setterTakings(`${named}const [searchParams] = useSearchParams()`)).toEqual([])
    expect(setterTakings("import { useSearchParamsPatch } from '../shared/useSearchParamsPatch'\nconst [p, patch] = useSearchParamsPatch()")).toEqual([])
    // A namesake from elsewhere is not the router's.
    expect(setterTakings("import { useSearchParams } from './mine'\nconst [p, s] = useSearchParams()")).toEqual([])
  })
})
