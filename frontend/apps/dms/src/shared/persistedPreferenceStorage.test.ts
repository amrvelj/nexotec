import { beforeEach, describe, expect, it, vi } from 'vitest'
import { clearLocalMirrors, readLocalMirror, removeMirrorsOfNobody, rememberUiLanguage, userMirrorKey, writeLocalMirror } from './persistedPreferenceStorage'

// This project's vitest runs with `environment: 'node'` (vite.config.ts),
// so there is no real `localStorage` global — a tiny in-memory stand-in is
// enough to exercise these two functions' own logic.
function installFakeLocalStorage() {
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
    key: (index: number) => [...store.keys()][index] ?? null,
    get length() {
      return store.size
    },
  })
  return store
}

interface Payload {
  schemaVersion: number
  density: string
}

const DEFAULTS: Payload = { schemaVersion: 1, density: 'default' }

describe('readLocalMirror', () => {
  beforeEach(() => {
    installFakeLocalStorage()
  })

  it('returns the defaults when nothing is stored', () => {
    expect(readLocalMirror('some-key', DEFAULTS)).toEqual(DEFAULTS)
  })

  it('merges a stored partial payload over the defaults', () => {
    writeLocalMirror('some-key', { density: 'comfortable' })
    expect(readLocalMirror('some-key', DEFAULTS)).toEqual({ schemaVersion: 1, density: 'comfortable' })
  })

  it('falls back to the defaults on corrupted JSON rather than throwing', () => {
    localStorage.setItem('some-key', '{not valid json')
    expect(readLocalMirror('some-key', DEFAULTS)).toEqual(DEFAULTS)
  })

  it('falls back to the defaults when localStorage itself throws (private mode, quota)', () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new Error('access denied')
      },
    })
    expect(readLocalMirror('some-key', DEFAULTS)).toEqual(DEFAULTS)
  })
})

describe('writeLocalMirror', () => {
  beforeEach(() => {
    installFakeLocalStorage()
  })

  it('round-trips through readLocalMirror', () => {
    writeLocalMirror('some-key', { schemaVersion: 1, density: 'compact' })
    expect(readLocalMirror('some-key', DEFAULTS)).toEqual({ schemaVersion: 1, density: 'compact' })
  })

  it('never throws even when the underlying store does', () => {
    vi.stubGlobal('localStorage', {
      setItem: () => {
        throw new Error('quota exceeded')
      },
    })
    expect(() => writeLocalMirror('some-key', DEFAULTS)).not.toThrow()
  })
})

describe('whose copy it is (KAN-1655)', () => {
  it('the copies that name no user go, the browser\'s last language and other keys stay', () => {
    const store = installFakeLocalStorage()
    rememberUiLanguage('fr')
    for (const old of ['grid.contacts', 'views.contacts', 'list.stock.keyFigures', 'detail.stock.openPoints']) store.set(`dms.preferences.${old}`, '{}')
    store.set(userMirrorKey('dms.preferences.grid.contacts', 'anna'), '{}')
    store.set('nexotec.push.optOut', '1')

    removeMirrorsOfNobody()

    expect([...store.keys()]).toEqual(['dms.preferences.ui', 'dms.preferences.grid.contacts@anna', 'nexotec.push.optOut'])
  })

  it('a reset clears the copies of its own user only', () => {
    const store = installFakeLocalStorage()
    for (const user of ['anna', 'beat']) for (const kind of ['grid', 'views']) store.set(userMirrorKey(`dms.preferences.${kind}.contacts`, user), '{}')

    clearLocalMirrors('dms.preferences.grid.', 'anna')

    expect([...store.keys()]).toEqual(['dms.preferences.views.contacts@anna', 'dms.preferences.grid.contacts@beat', 'dms.preferences.views.contacts@beat'])
  })

  it('a browser that denies storage is no failure', () => {
    vi.stubGlobal('localStorage', { get length() { throw new Error('denied') } })
    expect(() => removeMirrorsOfNobody()).not.toThrow()
  })
})
