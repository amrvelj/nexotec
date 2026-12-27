/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build, type Rolldown } from 'vite'
import { CHUNK_GROUPS, DEPENDENCY, ICONS, LOCALE, REACT, VENDOR } from '../../chunkGroups'
import { SUPPORTED_LANGUAGES } from '../i18n'
import { onDemandTexts } from '../i18n/bundleLoaders'

// KAN-991 (ADR-280): the code every visit loads is grouped by kind
// (chunkGroups.ts). Two things go wrong silently, and the build still passes:
// a pattern or group that catches too much moves code into the first download
// of every visit, and a group the bundler merges into the entry makes every
// screen's file import the entry, so that one edited screen renames most of
// the build and every browser downloads it again. The first half of this
// file holds the declaration; the second builds the app (in memory, about two
// seconds) and holds what came out.

const APP = join(dirname(fileURLToPath(import.meta.url)), '..', '..')
const inNodeModules = (path: string) => `/repo/frontend/node_modules/${path}`
const group = (name: string) => CHUNK_GROUPS.find((candidate) => candidate.name === name)

describe('the declared chunk groups', () => {
  it('names four groups, the narrower one first', () => {
    const byPriority = [...CHUNK_GROUPS].sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0))
    expect(byPriority.map((entry) => entry.name)).toEqual(['react', 'icons', 'vendor', 'shared'])
    // No two groups compete at one priority, where the order in the list would decide.
    expect(new Set(CHUNK_GROUPS.map((entry) => entry.priority)).size).toBe(CHUNK_GROUPS.length)
  })

  it('only react takes modules the entry does not reach', () => {
    const whole = CHUNK_GROUPS.filter((entry) => !entry.tags?.includes('$initial'))
    expect(whole.map((entry) => entry.name)).toEqual(['react'])
    // Held to one package family by a pattern, never open-ended.
    expect(whole.map((entry) => entry.test)).toEqual([REACT])
  })

  it('every group but shared is held to its pattern', () => {
    expect(group('icons')?.test).toBe(ICONS)
    expect(group('vendor')?.test).toBe(VENDOR)
    expect(group('shared')?.test).toBeUndefined()
  })

  it('icons and shared take only what a lazily loaded screen uses too', () => {
    // Without it, icons only the shell shows join the group, and a new icon
    // in the shell renames every file that imports `icons`.
    expect(group('icons')?.minShareCount).toBe(2)
    // Without it, the bundler merges the group into the entry.
    expect(group('shared')?.minShareCount).toBe(2)
  })

  it('the react pattern takes React and nothing named after it', () => {
    for (const path of ['react/index.js', 'react/jsx-runtime.js', 'react-dom/client.js', 'scheduler/index.js']) {
      expect(REACT.test(inNodeModules(path)), path).toBe(true)
    }
    expect(REACT.test('C:\\repo\\frontend\\node_modules\\react-dom\\client.js')).toBe(true)
    for (const path of [
      'react-i18next/dist/es/index.js',
      'react-router/dist/index.mjs',
      'react-router-dom/dist/index.mjs',
      '@tanstack/react-query/build/modern/index.js',
      '@tanstack/react-table/build/lib/index.mjs',
      'lucide-react/dist/esm/icons/car.js',
      '@mantine/core/esm/index.mjs',
    ]) {
      expect(REACT.test(inNodeModules(path)), path).toBe(false)
    }
  })

  it('the icons pattern takes lucide and nothing else', () => {
    expect(ICONS.test(inNodeModules('lucide-react/dist/esm/icons/car.js'))).toBe(true)
    expect(ICONS.test(inNodeModules('lucide-react/dist/esm/createLucideIcon.js'))).toBe(true)
    expect(ICONS.test('C:\\repo\\frontend\\node_modules\\lucide-react\\dist\\esm\\icons\\car.js')).toBe(true)
    for (const path of ['react/index.js', '@mantine/core/esm/index.mjs', 'lucide/dist/esm/icons/car.js']) {
      expect(ICONS.test(inNodeModules(path)), path).toBe(false)
    }
  })

  it("the vendor pattern takes dependencies, never the icons, the app's or the UI kit's own source", () => {
    for (const pattern of [DEPENDENCY, VENDOR]) {
      expect(pattern.test(inNodeModules('@mantine/core/esm/index.mjs'))).toBe(true)
      expect(pattern.test('C:\\repo\\frontend\\node_modules\\@mantine\\core\\esm\\index.mjs')).toBe(true)
      expect(pattern.test('/repo/frontend/apps/dms/src/App.tsx')).toBe(false)
      expect(pattern.test('/repo/frontend/packages/ui-kit/src/index.ts')).toBe(false)
    }
    // An icon only the entry uses must stay in the entry, not land in vendor:
    // there a new icon in the shell would rename every file that imports vendor.
    expect(DEPENDENCY.test(inNodeModules('lucide-react/dist/esm/icons/car.js'))).toBe(true)
    expect(VENDOR.test(inNodeModules('lucide-react/dist/esm/icons/car.js'))).toBe(false)
    expect(VENDOR.test('C:\\repo\\frontend\\node_modules\\lucide-react\\dist\\esm\\icons\\car.js')).toBe(false)
    expect(VENDOR.test(inNodeModules('lucide/dist/esm/icons/car.js'))).toBe(true)
  })

  it('no group takes the texts, and the locale pattern is the text bundles and nothing else of the app', () => {
    // KAN-992: no language is start-up code, so none is in a group.
    expect(CHUNK_GROUPS.filter((entry) => entry.test === LOCALE || entry.name === 'locale')).toEqual([])
    expect(LOCALE.test('/repo/frontend/apps/dms/src/i18n/locales/en.ts')).toBe(true)
    expect(LOCALE.test('/repo/frontend/apps/dms/src/i18n/locales/en/common.json')).toBe(true)
    expect(LOCALE.test('/repo/frontend/apps/dms/src/i18n/index.ts')).toBe(false)
    expect(LOCALE.test('/repo/frontend/apps/dms/src/modules/account/components/LoginPage.tsx')).toBe(false)
  })
})

describe('the chunks of a production build', () => {
  let chunks: Rolldown.OutputChunk[]
  let html: string
  const named = (name: string) => chunks.filter((chunk) => chunk.name === name)
  const only = (name: string) => {
    const found = named(name)
    expect(found.map((chunk) => chunk.fileName), name).toHaveLength(1)
    return found[0]
  }
  const fromApp = (id: string) => !DEPENDENCY.test(id) && !id.startsWith('\0')

  beforeAll(async () => {
    // The test runner sets NODE_ENV to "test", and a build follows NODE_ENV:
    // without this it would bundle React's development code, which is not
    // what ships.
    vi.stubEnv('NODE_ENV', 'production')
    let result: Awaited<ReturnType<typeof build>>
    try {
      result = await build({ root: APP, configFile: join(APP, 'vite.config.ts'), logLevel: 'silent', build: { write: false } })
    } finally {
      vi.unstubAllEnvs()
    }
    const output = (Array.isArray(result) ? result[0] : (result as Rolldown.RolldownOutput)).output
    chunks = output.filter((file): file is Rolldown.OutputChunk => file.type === 'chunk')
    const page = output.find((file) => file.type === 'asset' && file.fileName === 'index.html')
    html = String(page && page.type === 'asset' ? page.source : '')
  })

  it('is the build that ships, not a development build', () => {
    const modules = chunks.flatMap((chunk) => chunk.moduleIds)
    expect(modules.filter((id) => /\.development\.[cm]?js$/.test(id))).toEqual([])
    expect(modules.some((id) => /[\\/]react[\\/]cjs[\\/]react\.production\.js$/.test(id))).toBe(true)
  })

  it('nothing imports the entry file', () => {
    // The entry names every lazily loaded screen's file, so it is renamed
    // whenever one of them changes. A file that imports it is renamed with it.
    const entries = chunks.filter((chunk) => chunk.isEntry)
    expect(entries).toHaveLength(1)
    const importers = chunks.filter((chunk) => chunk.imports.includes(entries[0].fileName))
    expect(importers.map((chunk) => chunk.fileName)).toEqual([])
  })

  it('the page preloads the four groups and the bundler runtime, nothing else', () => {
    const preloaded = [...html.matchAll(/<link rel="modulepreload"[^>]*href="\/([^"]+)"/g)].map((match) => match[1])
    const names = preloaded.map((fileName) => chunks.find((chunk) => chunk.fileName === fileName)?.name)
    expect([...names].sort()).toEqual(['icons', 'react', 'rolldown-runtime', 'shared', 'vendor'])
  })

  it('each group is one file and holds its own kind', () => {
    expect(only('react').moduleIds.filter((id) => !REACT.test(id))).toEqual([])
    expect(only('icons').moduleIds.filter((id) => !ICONS.test(id))).toEqual([])
    expect(only('vendor').moduleIds.filter(fromApp)).toEqual([])
    expect(only('shared').moduleIds.filter((id) => DEPENDENCY.test(id))).toEqual([])
  })

  it('React is in no other file, and no icon is in vendor or shared', () => {
    const reactElsewhere = chunks.filter((chunk) => chunk.name !== 'react').flatMap((chunk) => chunk.moduleIds.filter((id) => REACT.test(id)))
    expect(reactElsewhere).toEqual([])
    // An icon is in `icons` (the entry and a screen use it), in the entry
    // (only the shell shows it) or with the screens that use it.
    const misplaced = [...named('vendor'), ...named('shared')].flatMap((chunk) => chunk.moduleIds.filter((id) => ICONS.test(id)))
    expect(misplaced).toEqual([])
  })

  // KAN-992: what the page loads before any code of ours runs is the entry
  // and every file it imports, directly or through another.
  const reachedFrom = (roots: Rolldown.OutputChunk[]) => {
    const byFileName = new Map(chunks.map((chunk) => [chunk.fileName, chunk]))
    const reached = new Set<Rolldown.OutputChunk>()
    const reach = (chunk: Rolldown.OutputChunk | undefined) => {
      if (!chunk || reached.has(chunk)) return
      reached.add(chunk)
      chunk.imports.forEach((fileName) => reach(byFileName.get(fileName)))
    }
    roots.forEach(reach)
    return reached
  }
  /** KAN-1045: the kit's calendar, the one file of the kit that loads on demand, and its library. */
  const CALENDAR = /[\\/]ui-kit[\\/]src[\\/]components[\\/]DateCalendar\.tsx$/
  const CALENDAR_LIBRARY = /[\\/]node_modules[\\/](?:@mantine[\\/]dates|dayjs)[\\/]/
  const startUpChunks = () => reachedFrom(chunks.filter((chunk) => chunk.isEntry))
  const texts = (chunk: Rolldown.OutputChunk) => chunk.moduleIds.filter((id) => LOCALE.test(id))

  it('no language is start-up code: each part of each is one file of its own, fetched on demand', () => {
    // English, the fallback, included (KAN-992).
    const startUp = startUpChunks()
    expect([...startUp].map((chunk) => chunk.name).sort()).toEqual(['icons', 'index', 'react', 'rolldown-runtime', 'shared', 'vendor'])
    expect([...startUp].flatMap(texts)).toEqual([])

    const parts = Object.keys(onDemandTexts.loaders.en)
    const withTexts = chunks.filter((chunk) => texts(chunk).length > 0)
    expect(withTexts.map((chunk) => chunk.name).sort()).toEqual(
      SUPPORTED_LANGUAGES.flatMap((language) => parts.map((part) => `${language}.${part}`)).sort(),
    )
    for (const chunk of withTexts) {
      // Its own language and part and nothing else: its index file and the
      // namespace files of that part (textParts.json), …
      const [language, part] = chunk.name.split('.')
      const foreign = chunk.moduleIds.filter((id) => {
        const own = new RegExp(`[\\/]locales[\\/]${language}[\\/]([^\\/.]+)[^\\/]*\\.json$`).exec(id)
        if (own) return onDemandTexts.partOf[own[1]] !== part
        return !new RegExp(`[\\/]locales[\\/]${language}\\.${part}\\.ts$`).test(id)
      })
      expect(foreign, chunk.name).toEqual([])
      // … reached by a dynamic import only: no file loads it on the way to another.
      expect(chunk.isDynamicEntry, chunk.name).toBe(true)
      expect(chunks.filter((other) => other.imports.includes(chunk.fileName)).map((other) => other.fileName), chunk.name).toEqual([])
      // … and named by the entry alone (src/i18n/bundleLoaders.ts). A file
      // that names it is renamed with every changed text, and so is every
      // file that imports that one: from `shared` it was 121 of 186 files.
      const namedBy = chunks.filter((other) => other.dynamicImports.includes(chunk.fileName))
      expect(namedBy.map((other) => (other.isEntry ? 'the entry' : other.fileName)), chunk.name).toEqual(['the entry'])
    }
  })

  describe('the texts a screen uses are in the parts it waits for (KAN-992, ADR-305)', () => {
    // A key is found by its namespace in a string literal: `'serviceOrder.` or
    // a template that starts so. A namespace that no literal names with a dot
    // is found by its bare name (`'creditBlockDialog'`, a prefix the code adds
    // a key to). What this reads is the source of every app and UI-kit module
    // in the files that load, so a module counts as soon as it loads, rendered
    // or not. Not seen: a key built from a variable that holds a namespace
    // written with a dot elsewhere (`ns + '.title'`), and a key the server
    // sends (grid column labels, notification texts); keep such namespaces in
    // a part the screen names anyway. A use this misses still shows its text:
    // the missing key fetches its part, after a brief marker.
    const namespaces = Object.keys(onDemandTexts.partOf)
    const dotted = new RegExp(`['"\`](${namespaces.join('|')})\\.[A-Za-z0-9_$]`, 'g')
    const sourceOf = new Map<string, string>()
    const source = (id: string) => {
      const path = id.split('?')[0]
      if (!sourceOf.has(path)) sourceOf.set(path, /\.(tsx?|jsx?)$/.test(path) && existsSync(path) ? readFileSync(path, 'utf-8') : '')
      return sourceOf.get(path) ?? ''
    }
    const ownModules = (chunk: Rolldown.OutputChunk) => chunk.moduleIds.filter((id) => fromApp(id) && !LOCALE.test(id))
    let bare: RegExp
    const used = (chunk: Rolldown.OutputChunk) =>
      ownModules(chunk).flatMap((id) => {
        const code = source(id)
        return [...code.matchAll(dotted), ...code.matchAll(bare)].map((match) => `${match[1]} (${relative(APP, id.split('?')[0])})`)
      })
    const partOfUse = (use: string) => onDemandTexts.partOf[use.split(' ')[0]]

    beforeAll(() => {
      const named = new Set(chunks.flatMap((chunk) => ownModules(chunk)).flatMap((id) => [...source(id).matchAll(dotted)].map((match) => match[1])))
      const neverDotted = namespaces.filter((namespace) => !named.has(namespace))
      bare = neverDotted.length ? new RegExp(`['"\`](${neverDotted.join('|')})['"\`]`, 'g') : /$^/g
    })

    it('the start-up code uses core texts only', () => {
      const outside = [...startUpChunks()].flatMap(used).filter((use) => partOfUse(use) !== 'core')
      // Each entry: namespace (module). Move the namespace to "core" in
      // textParts.json, or the module out of the start-up code.
      expect([...new Set(outside)].sort()).toEqual([])
    })

    it('a screen that names its parts in App.tsx uses no other', () => {
      const app = readFileSync(join(APP, 'src', 'App.tsx'), 'utf-8')
      const declared = [...app.matchAll(/lazyPage\(\s*\(\) => import\('([^']+)'\),\s*'(\w+)'(?:,\s*\[([^\]]*)\])?\s*,?\s*\)/g)].map(
        ([, path, name, list]) => ({ path, name, parts: list === undefined ? undefined : [...list.matchAll(/'(\w+)'/g)].map((m) => m[1]) }),
      )
      // Every lazyPage call is read (one written another way would drop out
      // of this check unseen), and the screens are there.
      expect(declared.length).toBe((app.match(/lazyPage\(/g) ?? []).length)
      expect(declared.length).toBeGreaterThan(60)
      const startUp = startUpChunks()
      const offenders: string[] = []
      for (const { path, name, parts } of declared) {
        if (parts === undefined) continue
        const facade = chunks.find(
          (chunk) => chunk.isDynamicEntry && chunk.facadeModuleId !== null && /\.[jt]sx?$/.test(chunk.facadeModuleId) && chunk.facadeModuleId.replace(/\.[jt]sx?$/, '') === join(APP, 'src', path),
        )
        expect(facade, `${name}: no file of its own in the build`).toBeDefined()
        const loads = [...reachedFrom([facade!])].filter((chunk) => !startUp.has(chunk))
        const allowed = new Set(['core', ...parts])
        for (const use of new Set(loads.flatMap(used))) if (!allowed.has(partOfUse(use))) offenders.push(`${name}: ${use} is in '${partOfUse(use)}'`)
      }
      // Name the part in the screen's lazyPage(…) in App.tsx, or move the
      // namespace to a part it names (textParts.json).
      expect(offenders.sort()).toEqual([])
    })

    it('every screen that loads on demand is a lazyPage of App.tsx; beside them only the kit’s calendar does', () => {
      // Another dynamic import would load code whose texts no declaration covers. The calendar is
      // kit code: its words come in as props from the field that opens it, so it uses none.
      const app = readFileSync(join(APP, 'src', 'App.tsx'), 'utf-8')
      const screens = chunks.filter((chunk) => chunk.isDynamicEntry && texts(chunk).length === 0)
      const notInApp = screens.filter((chunk) => {
        const id = chunk.facadeModuleId ?? ''
        const path = './' + relative(join(APP, 'src'), id).replace(/\\/g, '/').replace(/\.[jt]sx?$/, '')
        return !app.includes(`import('${path}')`)
      })
      expect(notInApp.map((chunk) => chunk.facadeModuleId?.replace(/^.*[\\/]ui-kit[\\/]src[\\/]/, ''))).toEqual(['components/DateCalendar.tsx'])
      expect(notInApp.flatMap(used)).toEqual([])
    })
  })

  it('the calendar and its library are in one file, fetched when a calendar is first opened (KAN-1045)', () => {
    const holding = chunks.filter((chunk) => chunk.moduleIds.some((id) => CALENDAR.test(id) || CALENDAR_LIBRARY.test(id)))
    expect(holding.map((chunk) => chunk.name)).toEqual(['DateCalendar'])
    expect(holding[0].isDynamicEntry).toBe(true)
    // No file loads it on the way to another: not at the start, and not with a screen of dates.
    expect(chunks.filter((chunk) => chunk.imports.includes(holding[0].fileName)).map((chunk) => chunk.name)).toEqual([])
  })

  it('the bundled grid schemas are in no start-up file, and in one file only (KAN-946)', () => {
    // 61 kB that only a screen with a grid reads (shared/grid/gridDefaults.ts).
    const holders = chunks.filter((chunk) => chunk.moduleIds.some((id) => /[\\/]api[\\/]gridSchemas\.json$/.test(id)))
    expect(holders).toHaveLength(1)
    expect(startUpChunks().has(holders[0])).toBe(false)
  })

  it('no start-up file holds a screen that loads on demand', () => {
    // KAN-233: the sign-in is the one page of the first download (lazy-routes.test.ts).
    const startUp = chunks.filter((chunk) => chunk.isEntry || ['vendor', 'shared'].includes(chunk.name))
    // A screen is a file named …Page.tsx; AuthScreen.tsx beside LoginPage.tsx is the sign-in's own frame.
    const pages = startUp.flatMap((chunk) => chunk.moduleIds.filter((id) => /[\\/]src[\\/].*Page\.tsx$/.test(id)))
    expect(pages.map((id) => id.replace(/^.*[\\/]src[\\/]/, 'src/'))).toEqual(['src/modules/account/components/LoginPage.tsx'])
  })
})
