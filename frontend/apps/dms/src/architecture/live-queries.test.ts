import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import { DEFAULT_STALE_TIME_MS, LIVE_QUERY, createQueryClient } from '../api/queryClient'

/**
 * KAN-993: the app's QueryClient counts an answer fresh for 30 seconds
 * (api/queryClient.ts). This guard holds the three things that keep that safe.
 */
const SRC = join(__dirname, '..')

const read = (path: string) => readFileSync(join(SRC, path), 'utf8')

function productionFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) {
      if (name !== 'test' && name !== 'architecture') productionFiles(path, out)
    } else if (/\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) && !name.endsWith('.d.ts')) {
      out.push(relative(SRC, path))
    }
  }
  return out
}

describe('query freshness (KAN-993)', () => {
  it('the app builds its one QueryClient with the chosen default', () => {
    expect(read('main.tsx')).toMatch(/const queryClient = createQueryClient\(\)/)
    expect(read('main.tsx')).not.toMatch(/new QueryClient\(/)
    expect(createQueryClient().getDefaultOptions().queries?.staleTime).toBe(DEFAULT_STALE_TIME_MS)
    expect(DEFAULT_STALE_TIME_MS).toBe(30_000)
    expect(LIVE_QUERY.staleTime).toBe(0)
  })

  // The screens that follow other people's work as it happens (ticket criterion 2).
  // Each named file spreads LIVE_QUERY into the named query.
  const LIVE: Array<[file: string, query: RegExp, count: number]> = [
    ['modules/planning/pages/PlannerDayPage.tsx', /\$\{planningPath\}\/day\?/, 1], // the planner day
    ['modules/account/components/NotificationInbox.tsx', /\/me\/notifications\?limit=/, 1], // the notification inbox
    ['shared/useNotifications.ts', /\/me\/notifications\/unread-count/, 1], // the unread count
    ['modules/worktime/myStamp.ts', /\/my-stamp`/, 1], // «Kommen» / «Gehen»: stamped on the phone, seen on the PC (KAN-1876)
    ['modules/worktime/pages/TimePage.tsx', /personDaysQuery\(dealershipId, userId, now, now, \{ poll: true \}\)/, 1], // today, whose sum grows by itself (KAN-1876)
    ['modules/worktime/components/PhoneToday.tsx', /personDaysQuery\(dealershipId, userId, now, now, \{ poll: true \}\)/, 1], // the same on the phone
    ['shared/useStatusPage.ts', /\/status`/, 1], // the status page and its indicator
    ['shared/supportSession/useSupportSession.ts', /\/me\/support-session/, 1], // the support session
    ['modules/stock/components/stock-detail/PublishingTab.tsx', /\/publishing\/autoscout24`/, 1], // publishing status (one marketplace, KAN-949)
    ['modules/stock/components/stock-detail/CarBadges.tsx', /\/publishing\/autoscout24`/, 1], // the car page's listing badge (KAN-1265)
    ['modules/stock/components/stock-detail/CarOpenPoints.tsx', /\/publishing\/autoscout24`/, 1], // the car page's open point «Nicht publiziert» (KAN-1265)
    ['modules/aftersales/pages/WorkshopMyDayPage.tsx', /\/technician\/today/, 1], // the technician's day
    ['modules/aftersales/pages/WorkshopJobPage.tsx', /\/technician\/jobs\/\$\{jobId\}`/, 1], // the technician's job
  ]

  it.each(LIVE)('%s keeps its live query live', (file, query, count) => {
    const source = read(file)
    expect(source).toMatch(/import \{ LIVE_QUERY \} from '[./]+\/api\/queryClient'/)
    const calls = source.split(/use(?:Infinite)?Query\(\{/).slice(1)
    const matching = calls.filter((call) => query.test(call.split('\n  })')[0]))
    expect(matching).toHaveLength(count)
    for (const call of matching) expect(call.split('\n  })')[0]).toContain('...LIVE_QUERY')
  })

  it('every imperative fetchQuery says how fresh its answer must be', () => {
    // fetchQuery answers from the cache while the entry is fresh: a read made
    // to learn what the server holds now (a version to write under, a list a
    // full replace is built from) must say `staleTime: 0`, a read happy with
    // the cache must say so too. Never the silent default.
    const offenders: string[] = []
    for (const file of productionFiles(SRC)) {
      const source = read(file)
      const parts = source.split(/\.fetch(?:Infinite)?Query\(/).slice(1)
      for (const part of parts) {
        const call = part.slice(0, 600)
        if (!/staleTime:/.test(call)) offenders.push(file)
      }
    }
    expect(offenders).toEqual([])
  })
})

describe('reads made over POST (KAN-1037, ADR-300)', () => {
  // The endpoints whose server side writes nothing at all. A POST to one of them passes
  // `{ readOnly: true }` so it does not mark the whole cache stale; any other POST is a write.
  const READS_OVER_POST: Array<[file: string, path: RegExp]> = [
    ['modules/admin/components/standardTexts/StandardTextEditor.tsx', /\/standard-text-previews`/],
    ['modules/admin/components/numberRanges/NumberRangeDialog.tsx', /\/number-range-previews`/],
  ]
  // A call from `api` / `.post` up to the end of its argument list, closing paren included.
  const postCalls = (source: string) => [...source.matchAll(/api\s*\.post(?:<[^>]*>)?\(([\s\S]*?)\)\s*(?:\n|\.then|$)/g)].map((m) => m[1])

  it.each(READS_OVER_POST)('%s sends its preview as a read', (file, path) => {
    const calls = postCalls(read(file)).filter((args) => path.test(args))
    expect(calls).toHaveLength(1)
    expect(calls[0]).toMatch(/\{\s*readOnly: true,?\s*\}/)
  })

  it('every POST to a preview endpoint is one of them, and nothing else claims readOnly', () => {
    const offenders: string[] = []
    for (const file of productionFiles(SRC)) {
      for (const args of postCalls(read(file))) {
        const isPreview = /-previews`/.test(args)
        const claimsRead = /readOnly: true/.test(args)
        const listed = READS_OVER_POST.some(([f, path]) => f === file && path.test(args))
        if ((isPreview || claimsRead) && !listed) offenders.push(`${file}: ${args.slice(0, 80)}`)
      }
    }
    expect(offenders).toEqual([])
  })
})
