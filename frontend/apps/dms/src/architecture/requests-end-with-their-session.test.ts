import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * KAN-1645: the answer to a request of a session that has ended reaches nobody. It holds for every save because it
 * is decided in one place, `api/client.ts`; so no other file talks to the API, says that the session changes, or
 * takes its request out of the rule unnoticed.
 */
const SRC = join(__dirname, '..')

function filesWith(pattern: RegExp, dir: string = SRC): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' || name === 'architecture' ? [] : filesWith(pattern, path)
    if (!/\.tsx?$/.test(name) || /\.test\.tsx?$/.test(name)) return []
    return pattern.test(readFileSync(path, 'utf8')) ? [relative(SRC, path)] : []
  })
}

describe('a request ends with its session (KAN-1645)', () => {
  it('only these files send a request past `api/client.ts`, and none keeps an answer of a session', () => {
    expect(filesWith(/(?<![\w.])fetch\(/)).toEqual([
      'api/client.ts',
      'i18n/runtimeTranslations.ts', // the published texts, everybody's, and the report of a missing one
      'modules/sales/handoverTrial/offline.ts', // the page's own HTML, kept to open without reception (KAN-1777)
      'shared/address/googlePlaces.ts', // Google, not the API
    ])
  })

  it('the session of the requests ends where the cache is emptied, nowhere else', () => {
    expect(filesWith(/endTheSessionOfRequests\(\)/)).toEqual(['api/client.ts', 'auth/holderOfTheCache.ts'])
  })

  // Each writes nothing of a session into the cache, and would stop working if its answer never came.
  it('only these requests outlive their session', () => {
    expect(filesWith(/outlivesSession: true/)).toEqual([
      'auth/AuthContext.tsx', // the change of session itself
      'layout/recentRecords.ts', // the user's own list, checked against who is signed in
      'shared/OutboxDrainAction.tsx', // every Betrieb's events
      'shared/supportSession/SupportSessionBanner.tsx', // the end of a support session, said by the next read
      'shared/usePersistedPreference.ts', // the user's own preferences, checked against who is signed in
      'shared/webPush.ts', // this browser's subscription
    ])
  })
})
