import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SecretScan, { drivePasswords, filesHolding, holdsSecret } from './secretScan'
import { resolveTarget, shown } from './target'

// KAN-1010, review of PR-1: no password in a drive's record (finding 1), and no credential in a
// refusal's message (finding 3). The reporter's run-level behaviour - a step titled with a typed
// password fails the run with exit code 1 - was proven by hand with `fill` in signIn (PR-1's notes).

describe('holdsSecret', () => {
  it('finds a password inside a step title as Playwright writes it', () => {
    expect(holdsSecret(['Fill "s3cr3t-Pw!"'], ['s3cr3t-Pw!'])).toBe(true)
    expect(holdsSecret(['Fill "claude@example"', undefined], ['s3cr3t-Pw!'])).toBe(false)
  })

  it('never matches an unset password, which would match everything', () => {
    expect(holdsSecret(['anything'], [''])).toBe(false)
  })
})

describe('filesHolding', () => {
  it('names each file under the folders that holds a password, nested ones included', () => {
    const root = mkdtempSync(join(tmpdir(), 'drive-record-'))
    mkdirSync(join(root, 'data'))
    writeFileSync(join(root, 'index.html'), '<p>Fill "e-mail"</p>')
    writeFileSync(join(root, 'data', 'step.json'), '{"title":"Fill \\"s3cr3t-Pw!\\""}')
    expect(filesHolding([root, join(root, 'missing')], ['s3cr3t-Pw!'])).toEqual([join(root, 'data', 'step.json')])
    expect(filesHolding([root], [])).toEqual([])
  })
})

describe('drivePasswords', () => {
  it('reads the three variables and leaves out the unset ones', () => {
    expect(
      drivePasswords({ DMS_TEST_BETRIEB_MANAGER_PASSWORD: 'a', DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD: '', OTHER: 'x' }),
    ).toEqual(['a'])
  })
})

describe('a refusal shows no credential', () => {
  it.each([
    'https://user:s3cr3t-Pw!@dms-staging-tb9w.onrender.com',
    'https://dms-staging-tb9w.onrender.com/?token=s3cr3t-Pw!',
    'https://evil.example/#s3cr3t-Pw!',
  ])('%s', (raw) => {
    const refused = resolveTarget(raw)
    expect(refused).toBeInstanceOf(Error)
    expect((refused as Error).message).not.toContain('s3cr3t-Pw!')
  })

  it('shows scheme, host and path, and nothing for what is not a URL', () => {
    expect(shown('https://u:p@evil.example:8443/a/b?q=1#f')).toBe('https://evil.example:8443/a/b')
    expect(shown('not a url s3cr3t')).toBe('The address given')
  })
})

describe('SecretScan', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
  })

  it('reads its folders where the config file is, wherever the run started (KAN-1177, review 1, F9)', async () => {
    vi.stubEnv('DMS_TEST_BETRIEB_MANAGER_PASSWORD', 'nicht-im-Bild-7781')
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const root = mkdtempSync(join(tmpdir(), 'drive-scan-'))
    mkdirSync(join(root, 'steps'))
    writeFileSync(join(root, 'steps', 'steps.json'), '{"error": "nicht-im-Bild-7781"}')
    const scan = new SecretScan({ folders: ['./steps'] })
    scan.onBegin({ configFile: join(root, 'playwright.drives.config.ts') } as never)
    expect(await scan.onEnd()).toEqual({ status: 'failed' })
  })

  it('writes its verdict for the robot beside the config file, clean or not, never what it found (KAN-1171)', async () => {
    vi.stubEnv('DMS_TEST_BETRIEB_MANAGER_PASSWORD', 'nicht-im-Bild-7781')
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const root = mkdtempSync(join(tmpdir(), 'drive-verdict-'))
    mkdirSync(join(root, 'record'))
    const config = { configFile: join(root, 'playwright.drives.config.ts') } as never
    const verdict = join(root, 'secret-scan.json')
    writeFileSync(verdict, '{"clean": true}')

    const clean = new SecretScan({ folders: ['./record'], verdictFile: './secret-scan.json' })
    clean.onBegin(config)
    expect(existsSync(verdict)).toBe(false) // an earlier run's verdict never speaks for this one
    expect(await clean.onEnd()).toBeUndefined()
    expect(JSON.parse(readFileSync(verdict, 'utf8'))).toEqual({ clean: true })

    writeFileSync(join(root, 'record', 'index.html'), 'nicht-im-Bild-7781')
    const leaking = new SecretScan({ folders: ['./record'], verdictFile: './secret-scan.json' })
    leaking.onBegin(config)
    expect(await leaking.onEnd()).toEqual({ status: 'failed' })
    expect(readFileSync(verdict, 'utf8')).toBe('{"clean":false}\n')
  })
})
