import { describe, expect, it } from 'vitest'
import { runVin } from './records'
import { LOCAL_DEFAULT, mayNavigate, resolveTarget, STAGING_ORIGIN, type Target } from './target'
import { passwordOf, USERS } from './users'

// KAN-1010 criterion 1: «a drive refuses every address other than staging's or a local one», and
// «no password is in the repository». The rules are pure, so they are proven here without a browser.

function target(raw: string | undefined): Target {
  const resolved = resolveTarget(raw)
  if (resolved instanceof Error) throw resolved
  return resolved
}

describe('resolveTarget', () => {
  it('runs against the local dev server when nothing is named', () => {
    expect(target(undefined)).toEqual({ origin: LOCAL_DEFAULT, kind: 'local' })
    expect(target('  ')).toEqual({ origin: LOCAL_DEFAULT, kind: 'local' })
  })

  it("takes staging's own origin, with or without the slash", () => {
    expect(target(STAGING_ORIGIN)).toEqual({ origin: STAGING_ORIGIN, kind: 'staging' })
    expect(target(`${STAGING_ORIGIN}/`)).toEqual({ origin: STAGING_ORIGIN, kind: 'staging' })
  })

  it('takes a loopback address on any port', () => {
    expect(target('http://127.0.0.1:4173')).toEqual({ origin: 'http://127.0.0.1:4173', kind: 'local' })
    expect(target('http://[::1]:5173')).toEqual({ origin: 'http://[::1]:5173', kind: 'local' })
    expect(target('https://localhost:8443')).toEqual({ origin: 'https://localhost:8443', kind: 'local' })
  })

  it.each([
    ['production or any other host', 'https://app.nexotec.ch'],
    ['staging over plain http', 'http://dms-staging-tb9w.onrender.com'],
    ['a look-alike of staging', 'https://dms-staging-tb9w.onrender.com.example.com'],
    ['another Render service', 'https://dms-staging-other.onrender.com'],
    ['staging with a path', `${STAGING_ORIGIN}/login`],
    ['staging with a query', `${STAGING_ORIGIN}/?next=https://evil.example`],
    ['staging with a user part', 'https://user@dms-staging-tb9w.onrender.com'],
    ['a user part that names localhost', 'http://localhost@evil.example'],
    ['a private network address', 'http://192.168.1.20:5173'],
    ['another scheme', 'file:///etc/passwd'],
    ['no URL at all', 'staging'],
  ])('refuses %s', (_, raw) => {
    const resolved = resolveTarget(raw)
    expect(resolved).toBeInstanceOf(Error)
    expect((resolved as Error).message).toContain(STAGING_ORIGIN)
  })
})

describe('mayNavigate', () => {
  const staging = target(STAGING_ORIGIN)
  const local = target(LOCAL_DEFAULT)

  it("lets a staging drive reach staging's own origin only", () => {
    expect(mayNavigate(staging, `${STAGING_ORIGIN}/v1/auth/login`)).toBe(true)
    expect(mayNavigate(staging, 'http://localhost:8000/v1/auth/me')).toBe(false)
    expect(mayNavigate(staging, 'https://fonts.example.com/font.woff2')).toBe(false)
  })

  it('lets a local drive reach the local API beside the dev server, and nothing outside the machine', () => {
    expect(mayNavigate(local, 'http://localhost:5173/aftersales')).toBe(true)
    expect(mayNavigate(local, 'http://localhost:8000/v1/auth/me')).toBe(true)
    expect(mayNavigate(local, `${STAGING_ORIGIN}/v1/auth/login`)).toBe(false)
  })

  it('lets the page keep its own in-memory documents and refuses what is not a URL', () => {
    expect(mayNavigate(staging, 'about:blank')).toBe(true)
    expect(mayNavigate(staging, 'data:image/png;base64,AAAA')).toBe(true)
    expect(mayNavigate(staging, 'not a url')).toBe(false)
  })
})

describe('passwordOf', () => {
  it('reads the password from its variable', () => {
    expect(passwordOf('technician', { DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD: 'x' })).toBe('x')
  })

  it('names the missing variable, never a value', () => {
    const missing = passwordOf('manager', { DMS_TEST_BETRIEB_SELLER_PASSWORD: 'secret-of-another-user' })
    expect(missing).toBeInstanceOf(Error)
    expect((missing as Error).message).toContain('DMS_TEST_BETRIEB_MANAGER_PASSWORD')
    expect((missing as Error).message).not.toContain('secret-of-another-user')
  })

  it("signs in only with the seed's three addresses", () => {
    for (const user of Object.values(USERS)) {
      expect(user.email.endsWith('@testgarage.nexotec-staging.example')).toBe(true)
    }
  })
})

describe('runVin', () => {
  it('is a VIN of 17 characters without I, O or Q, different for runs a millisecond apart', () => {
    const now = Date.UTC(2026, 11, 14, 14, 0, 0)
    const vin = runVin(now)
    expect(vin).toMatch(/^[A-HJ-NPR-Z0-9]{17}$/)
    expect(vin.startsWith('NXTDRV')).toBe(true)
    expect(runVin(now + 1)).not.toBe(vin)
  })

  it('keeps 17 characters for a small clock value too', () => {
    expect(runVin(42)).toBe('NXTDRV00000000042')
  })
})
