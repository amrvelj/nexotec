/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1330 (ADR-NEW-1330): the app never opens the browser's own box (`window.prompt`, `window.confirm`,
// `window.alert`). Its buttons are not in the user's language, it says nothing about what the step does,
// and an embedded browser shows nothing at all. A question is the kit's `FormDialog`; a message stands on
// the page. The source is parsed, not searched, so a comment, a text or a function of the file's own that
// happens to be called `confirm` is no finding. The kit is held to the same rule (keys read `ui-kit/…`).

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const KIT_ROOT = join(SRC_ROOT, '../../../packages/ui-kit/src')

const DIALOGS = new Set(['prompt', 'confirm', 'alert'])
const GLOBALS = new Set(['window', 'globalThis', 'self', 'top', 'parent'])

/** The names the file itself declares or imports: a call to one of them is not the browser's. */
function ownNames(source: ts.SourceFile): Set<string> {
  const names = new Set<string>()
  const visit = (node: ts.Node) => {
    if (
      (ts.isVariableDeclaration(node) || ts.isParameter(node) || ts.isBindingElement(node) || ts.isFunctionDeclaration(node) || ts.isImportSpecifier(node) || ts.isImportClause(node)) &&
      node.name && ts.isIdentifier(node.name)
    ) {
      names.add(node.name.text)
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return names
}

/** Each use of the browser's prompt, confirm or alert in `text`, as `line: code`. */
export function browserDialogs(text: string, fileName = 'x.tsx'): string[] {
  const source = ts.createSourceFile(fileName, text, ts.ScriptTarget.Latest, true, fileName.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const own = ownNames(source)
  const found: string[] = []
  const report = (node: ts.Node) =>
    found.push(`${source.getLineAndCharacterOfPosition(node.getStart()).line + 1}: ${node.getText().split('\n')[0]}`)
  const isGlobal = (node: ts.Expression): boolean => ts.isIdentifier(node) && GLOBALS.has(node.text) && !own.has(node.text)
  const visit = (node: ts.Node) => {
    if (ts.isPropertyAccessExpression(node) && isGlobal(node.expression) && DIALOGS.has(node.name.text)) report(node)
    else if (ts.isElementAccessExpression(node) && isGlobal(node.expression) && ts.isStringLiteralLike(node.argumentExpression) && DIALOGS.has(node.argumentExpression.text)) report(node)
    else if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && DIALOGS.has(node.expression.text) && !own.has(node.expression.text)) report(node)
    ts.forEachChild(node, visit)
  }
  visit(source)
  return found
}

function productionFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'node_modules' ? [] : productionFiles(path)
    return /\.tsx?$/.test(name) && !name.endsWith('.d.ts') && !name.includes('.test.') ? [path] : []
  })
}

describe('no browser dialog anywhere in the app (KAN-1330)', () => {
  it('no source file opens window.prompt, window.confirm or window.alert', () => {
    const files = [...productionFiles(SRC_ROOT), ...productionFiles(KIT_ROOT)]
    // An empty walk would pass vacuously.
    expect(files.length).toBeGreaterThan(300)
    const offenders = files.flatMap((file) => {
      const text = readFileSync(file, 'utf-8')
      // Parsing is the slow part: only a file that names one of the three is parsed.
      if (!/\b(?:prompt|confirm|alert)\b/.test(text)) return []
      const shown = file.startsWith(KIT_ROOT) ? `ui-kit/${relative(KIT_ROOT, file)}` : relative(SRC_ROOT, file)
      return browserDialogs(text, file).map((hit) => `${shown}:${hit}`)
    })
    expect(offenders).toEqual([])
  })

  it('finds every way to open one, and nothing else', () => {
    expect(browserDialogs("const reason = window.prompt('Grund')")).toHaveLength(1)
    expect(browserDialogs("if (window.confirm('?')) go()")).toHaveLength(1)
    expect(browserDialogs("globalThis.alert('x')")).toHaveLength(1)
    expect(browserDialogs("window?.alert('x')")).toHaveLength(1)
    expect(browserDialogs("window['confirm']('x')")).toHaveLength(1)
    expect(browserDialogs("alert('x')")).toHaveLength(1)
    expect(browserDialogs('const ask = window.prompt')).toHaveLength(1)
    expect(browserDialogs('const confirm = async () => {}\nvoid confirm()')).toEqual([])
    expect(browserDialogs('function Row({ confirm }: P) { return <a onClick={() => confirm()} /> }')).toEqual([])
    expect(browserDialogs("// window.prompt('x')\nconst text = 'window.alert(1)'")).toEqual([])
    expect(browserDialogs('dialog.confirm(); api.alert.send()')).toEqual([])
  })
})
