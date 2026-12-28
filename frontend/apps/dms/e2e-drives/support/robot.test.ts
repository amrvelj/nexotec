import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { DriveOutcome } from './outcome'
import {
  askForReset,
  type Clock,
  issueFor,
  judge,
  LEGAL_NAME,
  type Look,
  lookAtStaging,
  mayUpload,
  missingPasswords,
  outputLines,
  prepare,
  pullRequestOf,
  readScan,
  REPEAT_PAUSES_MS,
  RobotStop,
  sessionCookie,
  StagingApi,
  STEADY_LOOKS,
  STEADY_POLL_MS,
  type StepState,
  WAIT_DEADLINE_MS,
  waitForCommit,
} from './robot'

// KAN-1171: the robot of .github/workflows/drives.yml. Its rules are pure or take their fetch and
// clock as arguments, so they are proven here without staging, a browser or GitHub.

const SHA = 'a'.repeat(40)
const OTHER = 'b'.repeat(40)
const ORIGIN = 'https://dms-staging-tb9w.onrender.com'
const PASSWORDS = {
  DMS_TEST_BETRIEB_MANAGER_PASSWORD: 'Mgr-s3cr3t-Pw!',
  DMS_TEST_BETRIEB_SELLER_PASSWORD: 'Sel-s3cr3t-Pw!',
  DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD: 'Tec-s3cr3t-Pw!',
}

type FakeClock = Clock & { at: number; pauses: number[] }

/** A clock that only moves when the robot sleeps, and notes each pause. */
function fakeClock(): FakeClock {
  const clock: FakeClock = {
    at: 0,
    pauses: [],
    now: () => clock.at,
    sleep: async (ms) => {
      clock.at += ms
      clock.pauses.push(ms)
    },
  }
  return clock
}

describe('missingPasswords', () => {
  it('names the unset variables, never a value', () => {
    expect(missingPasswords(PASSWORDS)).toEqual([])
    expect(missingPasswords({ DMS_TEST_BETRIEB_SELLER_PASSWORD: 'x', DMS_TEST_BETRIEB_MANAGER_PASSWORD: '' })).toEqual([
      'DMS_TEST_BETRIEB_MANAGER_PASSWORD',
      'DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD',
    ])
  })
})

describe('lookAtStaging', () => {
  const answering = (response: Response | Error) =>
    (async () => {
      if (response instanceof Error) throw response
      return response
    }) as typeof fetch

  it('reads the commit /v1/healthz names', async () => {
    expect(await lookAtStaging(ORIGIN, answering(Response.json({ status: 'ok', commit: SHA })))).toEqual({ kind: 'commit', commit: SHA })
  })

  it('tells an answer without a commit from no answer', async () => {
    expect(await lookAtStaging(ORIGIN, answering(Response.json({ status: 'ok' })))).toEqual({ kind: 'unnamed' })
    expect(await lookAtStaging(ORIGIN, answering(Response.json({ status: 'ok', commit: 'main' })))).toEqual({ kind: 'unnamed' })
    expect(await lookAtStaging(ORIGIN, answering(new Response('Bad Gateway', { status: 502 })))).toEqual({ kind: 'silent', why: 'it answered 502' })
    expect(await lookAtStaging(ORIGIN, answering(new TypeError('fetch failed')))).toEqual({ kind: 'silent', why: 'no answer (TypeError)' })
  })
})

describe('waitForCommit', () => {
  const serves: Look = { kind: 'commit', commit: SHA }
  const badGateway: Look = { kind: 'silent', why: 'it answered 502' }

  it('goes on once staging serves the merge steadily, through its silence while Render swaps', async () => {
    const looks: Look[] = [
      { kind: 'commit', commit: OTHER },
      { kind: 'silent', why: 'it answered 503' },
      serves,
      serves,
      serves,
    ]
    const lines: string[] = []
    const clock = fakeClock()
    await waitForCommit(SHA, async () => looks.shift()!, (line) => lines.push(line), { clock, pollMs: 1000, deadlineMs: 60_000, steadyLooks: 3, steadyPollMs: 100 })
    expect(clock.pauses).toEqual([1000, 1000, 100, 100])
    expect(lines).toEqual([
      'Waiting for aaaaaaa: staging serves bbbbbbb.',
      'Waiting for aaaaaaa: staging gives no answer (it answered 503).',
      'Waiting for aaaaaaa: staging serves aaaaaaa; going on after 3 such looks in a row.',
      'Staging serves aaaaaaa (3 looks in a row).',
    ])
  })

  it('starts the count again at a 502, another commit or an unnamed answer after a good one (KAN-1840)', async () => {
    for (const between of [badGateway, { kind: 'commit', commit: OTHER }, { kind: 'unnamed' }] satisfies Look[]) {
      const looks: Look[] = [serves, serves, between, serves, serves, serves]
      const lines: string[] = []
      const clock = fakeClock()
      await waitForCommit(SHA, async () => looks.shift()!, (line) => lines.push(line), { clock, pollMs: 1000, steadyLooks: 3, steadyPollMs: 100 })
      expect(looks).toEqual([])
      expect(clock.pauses).toEqual([100, 100, 1000, 100, 100])
      expect(lines).toHaveLength(4)
      expect(lines.at(-1)).toBe('Staging serves aaaaaaa (3 looks in a row).')
    }
  })

  it('asks for quiet well past the seconds in which Render still answered 502', async () => {
    const clock = fakeClock()
    await waitForCommit(SHA, async () => serves, () => undefined, { clock })
    expect(clock.pauses).toEqual(Array(STEADY_LOOKS - 1).fill(STEADY_POLL_MS))
    expect(clock.at).toBeGreaterThanOrEqual(10_000)
  })

  it('stays within its deadline when staging stays down or never settles', async () => {
    const down = fakeClock()
    await expect(waitForCommit(SHA, async () => badGateway, () => undefined, { clock: down })).rejects.toThrow(
      'Staging did not serve aaaaaaa within 30 minutes: at the last look staging gives no answer (it answered 502).',
    )
    expect(down.at).toBeLessThanOrEqual(WAIT_DEADLINE_MS)

    let look = 0
    const flapping = fakeClock()
    await expect(waitForCommit(SHA, async () => (++look % 2 ? serves : badGateway), () => undefined, { clock: flapping })).rejects.toThrow(RobotStop)
    expect(flapping.at).toBeLessThanOrEqual(WAIT_DEADLINE_MS)
  })

  it('says so when the deadline ends the count, not that staging served something else', async () => {
    await expect(
      waitForCommit(SHA, async () => serves, () => undefined, { clock: fakeClock(), deadlineMs: 60_000, steadyLooks: 3, steadyPollMs: 40_000 }),
    ).rejects.toThrow('Staging did not serve aaaaaaa steadily within 1 minutes: it named it at the last 2 of the 3 looks in a row')
  })

  it('stops at its deadline and says what it saw last', async () => {
    const clock = fakeClock()
    const waiting = waitForCommit(SHA, async () => ({ kind: 'unnamed' }), () => undefined, { clock, pollMs: 1000, deadlineMs: 5000 })
    await expect(waiting).rejects.toThrow(RobotStop)
    await expect(waitForCommit(SHA, async () => ({ kind: 'unnamed' }), () => undefined, { clock: fakeClock(), pollMs: 1000, deadlineMs: 5000 })).rejects.toThrow(
      /did not serve aaaaaaa within 0 minutes: at the last look staging answers without naming its commit\. .*RENDER_GIT_COMMIT/,
    )
  })

  it('refuses anything but a full SHA', async () => {
    await expect(waitForCommit('aaaaaaa', async () => ({ kind: 'unnamed' }), () => undefined)).rejects.toThrow(/no full commit SHA/)
  })
})

describe('sessionCookie', () => {
  it("finds the session among the response's cookies", () => {
    expect(sessionCookie(['other=1; Path=/', 'dms_session=abc.def; Path=/; HttpOnly; SameSite=Strict'])).toBe('abc.def')
    expect(sessionCookie(['dms_session=; Max-Age=0'])).toBeNull()
    expect(sessionCookie([])).toBeNull()
  })
})

/** A staging that answers by route, and notes each request (without its body). */
function fakeStaging(routes: Record<string, (init: RequestInit) => Response>) {
  const calls: string[] = []
  const lines: string[] = []
  const clock = fakeClock()
  const fetchFn = (async (url: string | URL | Request, init: RequestInit = {}) => {
    const key = `${init.method ?? 'GET'} ${String(url).replace(ORIGIN, '')}`
    calls.push(key)
    const route = routes[key]
    if (!route) return new Response('{}', { status: 404 })
    return route(init)
  }) as typeof fetch
  return { calls, lines, clock, api: new StagingApi(ORIGIN, fetchFn, (line) => lines.push(line), clock) }
}

const signedIn = () => new Response('{}', { headers: { 'set-cookie': 'dms_session=sess-1; Path=/; HttpOnly' } })
const me = (overrides: Record<string, unknown> = {}) => () =>
  Response.json({ activeDealership: { legalName: LEGAL_NAME, status: 'active' }, mayDeliverEventsOnDemand: true, ...overrides })

describe('prepare', () => {
  it('signs in as the Geschäftsführer and delivers until nothing is pending', async () => {
    let round = 0
    const { calls, api } = fakeStaging({
      'POST /v1/auth/login': (init) => {
        expect(JSON.parse(String(init.body))).toEqual({ email: 'claude-geschaeftsfuehrer@testgarage.nexotec-staging.example', password: PASSWORDS.DMS_TEST_BETRIEB_MANAGER_PASSWORD })
        return signedIn()
      },
      'GET /v1/auth/me': (init) => {
        expect((init.headers as Record<string, string>).cookie).toBe('dms_session=sess-1')
        return me()()
      },
      'POST /v1/platform/outbox/drain': () => Response.json({ published: 3, morePending: ++round < 2 }),
    })
    const lines: string[] = []
    await prepare(api, PASSWORDS, (line) => lines.push(line))
    expect(calls).toEqual(['POST /v1/auth/login', 'GET /v1/auth/me', 'POST /v1/platform/outbox/drain', 'POST /v1/platform/outbox/drain'])
    expect(lines).toEqual([`The Geschäftsführer of «${LEGAL_NAME}» delivered the pending events (6).`])
  })

  it('refuses a business that is not the test Betrieb, trading and marked', async () => {
    for (const overrides of [
      { activeDealership: { legalName: 'Demo Garage AG', status: 'active' } },
      { activeDealership: { legalName: LEGAL_NAME, status: 'onboarding' } },
      { mayDeliverEventsOnDemand: false },
    ]) {
      const { calls, api } = fakeStaging({ 'POST /v1/auth/login': signedIn, 'GET /v1/auth/me': me(overrides) })
      await expect(prepare(api, PASSWORDS, () => undefined)).rejects.toThrow(RobotStop)
      expect(calls).not.toContain('POST /v1/platform/outbox/drain')
    }
  })

  it('names the variable of a refused password, never its value', async () => {
    const { api } = fakeStaging({ 'POST /v1/auth/login': () => new Response('{}', { status: 401 }) })
    const refused = prepare(api, PASSWORDS, () => undefined)
    await expect(refused).rejects.toThrow(/DMS_TEST_BETRIEB_MANAGER_PASSWORD/)
    await expect(prepare(api, PASSWORDS, () => undefined)).rejects.not.toThrow(new RegExp(PASSWORDS.DMS_TEST_BETRIEB_MANAGER_PASSWORD))
  })

  it("names the server's reason, and no URL when staging does not answer", async () => {
    const { api } = fakeStaging({
      'POST /v1/auth/login': signedIn,
      'GET /v1/auth/me': me(),
      'POST /v1/platform/outbox/drain': () => Response.json({ error: { code: 'forbidden', details: { reason: 'outbox_drain_not_in_production' } } }, { status: 403 }),
    })
    await expect(prepare(api, PASSWORDS, () => undefined)).rejects.toThrow('Delivering the pending events: the server answered 403 (outbox_drain_not_in_production).')
    const silent = new StagingApi(ORIGIN, (async () => {
      throw new TypeError(`fetch failed for ${ORIGIN}`)
    }) as typeof fetch)
    await expect(prepare(silent, PASSWORDS, () => undefined)).rejects.toThrow('Signing in as the manager: no answer from staging (TypeError).')
  })
})

describe('a passing 502, 503 or 504 (KAN-1840)', () => {
  const DRAIN = 'POST /v1/platform/outbox/drain'
  const RESET = 'POST /v1/platform/test-dealership/reset'
  const healthy = () => ({
    'POST /v1/auth/login': signedIn,
    'GET /v1/auth/me': me(),
    [DRAIN]: () => Response.json({ published: 0, morePending: false }),
    [RESET]: () => Response.json({ id: 'r1' }, { status: 202 }),
  })
  /** The route answers `statuses` first, then as it does when healthy. */
  const after = (statuses: number[], route: (init: RequestInit) => Response) => {
    const left = [...statuses]
    return (init: RequestInit) => (left.length ? new Response('Bad Gateway', { status: left.shift() }) : route(init))
  }

  it('a read recovers, and the log says it was repeated', async () => {
    const routes = healthy()
    const { calls, lines, clock, api } = fakeStaging({ ...routes, 'GET /v1/auth/me': after([502, 503, 504], routes['GET /v1/auth/me']) })
    await prepare(api, PASSWORDS, () => undefined)
    expect(calls).toEqual(['POST /v1/auth/login', ...Array(4).fill('GET /v1/auth/me'), DRAIN])
    expect(clock.pauses).toEqual(REPEAT_PAUSES_MS)
    expect(lines).toEqual([
      'Signing in as the manager: reading the session: the server answered 502; trying again in 5 s (1 of 3).',
      'Signing in as the manager: reading the session: the server answered 503; trying again in 10 s (2 of 3).',
      'Signing in as the manager: reading the session: the server answered 504; trying again in 15 s (3 of 3).',
    ])
  })

  it('a sign-in recovers', async () => {
    const { calls, api } = fakeStaging({ ...healthy(), 'POST /v1/auth/login': after([502], signedIn) })
    await prepare(api, PASSWORDS, () => undefined)
    expect(calls).toEqual(['POST /v1/auth/login', 'POST /v1/auth/login', 'GET /v1/auth/me', DRAIN])
  })

  it('the reset is asked for again, the drain is not', async () => {
    const routes = healthy()
    const reset = fakeStaging({ ...routes, [RESET]: after([502], routes[RESET]) })
    await askForReset(reset.api, PASSWORDS, () => undefined)
    expect(reset.calls.slice(2)).toEqual([RESET, RESET])

    const drain = fakeStaging({ ...routes, [DRAIN]: after([502], routes[DRAIN]) })
    await expect(prepare(drain.api, PASSWORDS, () => undefined)).rejects.toThrow('Delivering the pending events: the server answered 502.')
    expect(drain.calls.slice(2)).toEqual([DRAIN])
  })

  it('a server that stays down stops the robot with the same plain message', async () => {
    const { calls, clock, api } = fakeStaging({ 'POST /v1/auth/login': () => new Response('Bad Gateway', { status: 502 }) })
    await expect(prepare(api, PASSWORDS, () => undefined)).rejects.toThrow(new RobotStop('Signing in as the manager: the server answered 502.'))
    expect(calls).toHaveLength(REPEAT_PAUSES_MS.length + 1)
    expect(clock.at).toBe(30_000)
  })

  it('no other answer is repeated', async () => {
    for (const status of [401, 403, 404, 429, 500]) {
      const { calls, clock, api } = fakeStaging({ ...healthy(), 'GET /v1/auth/me': () => new Response('{}', { status }) })
      await expect(prepare(api, PASSWORDS, () => undefined)).rejects.toThrow(`the server answered ${status}`)
      expect(calls).toEqual(['POST /v1/auth/login', 'GET /v1/auth/me'])
      expect(clock.pauses).toEqual([])
    }
  })
})

describe('askForReset', () => {
  it('asks once, as the Geschäftsführer, and expects 202', async () => {
    const { calls, api } = fakeStaging({
      'POST /v1/auth/login': signedIn,
      'GET /v1/auth/me': me(),
      'POST /v1/platform/test-dealership/reset': () => Response.json({ id: 'r1' }, { status: 202 }),
    })
    const lines: string[] = []
    await askForReset(api, PASSWORDS, (line) => lines.push(line))
    expect(calls.at(-1)).toBe('POST /v1/platform/test-dealership/reset')
    expect(lines[0]).toMatch(/next deploy of staging carries it out/)
  })
})

describe('judge (ADR-367 (5): the exit code first)', () => {
  it.each([
    ['0', { clean: true }, 'green', false], // a green run keeps nothing (Anto, 2026-12-16, option B)
    ['1', { clean: true }, 'red', true],
    ['1', { clean: false }, 'leak', false],
    ['0', null, 'unfinished', false],
    ['1', null, 'unfinished', false],
    ['', { clean: true }, 'unfinished', false],
    [undefined, { clean: true }, 'unfinished', false],
  ] as const)('exit code %j, scan %j: %s', (code, scan, verdict, upload) => {
    expect(judge(code, scan)).toBe(verdict)
    expect(mayUpload(judge(code, scan))).toBe(upload)
  })

  it('reads the verdict file, and nothing from a file that is missing or not one', () => {
    const dir = mkdtempSync(join(tmpdir(), 'drive-verdict-'))
    writeFileSync(join(dir, 'clean.json'), '{"clean":true}\n')
    writeFileSync(join(dir, 'odd.json'), '{"clean":"yes"}')
    expect(readScan(join(dir, 'clean.json'))).toEqual({ clean: true })
    expect(readScan(join(dir, 'odd.json'))).toBeNull()
    expect(readScan(join(dir, 'missing.json'))).toBeNull()
  })
})

describe('issueFor', () => {
  const merge = { sha: SHA, subject: 'Merge pull request #612 from amrvelj/claude/x', repoUrl: 'https://github.com/amrvelj/nexotec' }
  const base = { merge, runUrl: 'https://github.com/amrvelj/nexotec/actions/runs/1', day: '2026-12-15', artifact: `drives-record-${SHA}` }
  const ok: StepState = { outcome: 'success' }
  const outcome: DriveOutcome = {
    status: 'failed',
    errors: 0,
    red: [
      { drive: 'Ein Werkstatttag: vom Auftrag bis «Rechnungsbereit»', file: 'slice1-workshop-day.drive.ts', project: 'drives', step: 'Er kontrolliert das Fahrzeug: bestanden' },
      { drive: 'Ein Auftrag entsteht, und das Fahrzeug ist da', file: 'slice1-order-and-arrival.drive.ts', project: 'drives', step: null },
    ],
  }

  it('names the drive, its step and the merge of a red run', () => {
    const { title, body } = issueFor({
      ...base,
      steps: { secrets: ok, wait: ok, prepare: ok, verdict: { outcome: 'failure', outputs: { verdict: 'red', upload: 'true' } }, reset: ok },
      outcome,
    })
    expect(title).toBe('Test drives red 2026-12-15 on aaaaaaa: «Ein Werkstatttag: vom Auftrag bis «Rechnungsbereit»» at the step «Er kontrolliert das Fahrzeug: bestanden» (+1 more)')
    expect(body).toContain(`https://github.com/amrvelj/nexotec/commit/${SHA}, PR #612`)
    expect(body).toContain('- «Ein Werkstatttag: vom Auftrag bis «Rechnungsbereit»» (slice1-workshop-day.drive.ts, project «drives») - red at the step «Er kontrolliert das Fahrzeug: bestanden».')
    expect(body).toContain('- «Ein Auftrag entsteht, und das Fahrzeug ist da» (slice1-order-and-arrival.drive.ts, project «drives») - red at no named step')
    // A paragraph of its own after the list, not a part of its last item.
    expect(body).toContain(`its timeout between two steps).\n\nThe record (HTML report and screenshots) is the run's artifact \`drives-record-${SHA}\``)
    expect(body).toContain('Run: https://github.com/amrvelj/nexotec/actions/runs/1')
    expect(body).toContain('not a merge gate (Route B)')
  })

  it('says why no drive ran, in the order the steps run', () => {
    const waited = issueFor({
      ...base,
      outcome: null,
      steps: { secrets: ok, wait: { outcome: 'failure', outputs: { reason: 'Staging did not serve aaaaaaa within 30 minutes.' } }, prepare: { outcome: 'skipped' } },
    })
    expect(waited.title).toBe('Test drives did not run 2026-12-15: staging did not serve aaaaaaa')
    expect(waited.body).toContain('Staging did not serve aaaaaaa within 30 minutes.')

    const unset = issueFor({ ...base, outcome: null, steps: { secrets: { outcome: 'failure', outputs: { reason: 'Not set: DMS_TEST_BETRIEB_SELLER_PASSWORD.' } } } })
    expect(unset.title).toBe('Test drives did not run 2026-12-15: repository secrets not set')
    expect(unset.body).toContain('Settings › Secrets and variables › Actions')

    const setUp = issueFor({ ...base, outcome: null, steps: {} })
    expect(setUp.title).toBe("Test drives red 2026-12-15 on aaaaaaa: the robot's job failed before the drives")
  })

  it('says a leaked record was deleted, and names no drive from it', () => {
    const { title, body } = issueFor({
      ...base,
      outcome,
      steps: { secrets: ok, wait: ok, prepare: ok, verdict: { outcome: 'failure', outputs: { verdict: 'leak', upload: 'false' } }, reset: { outcome: 'failure', outputs: { reason: 'x' } } },
    })
    expect(title).toBe('Test drives 2026-12-15 on aaaaaaa: a password was in the record (deleted, not uploaded)')
    expect(body).not.toContain('Werkstatttag')
    expect(body).toContain('Also failed: reset.')
  })

  it('reads the pull request from a merge commit or a squash', () => {
    expect(pullRequestOf('Merge pull request #592 from amrvelj/claude/lucid-cori-5q63zi')).toBe('592')
    expect(pullRequestOf('KAN-1171: the drives after every deploy (#640)')).toBe('640')
    expect(pullRequestOf('a commit pushed to main')).toBeNull()
  })

  it('puts the subject in code, so it mentions nobody and formats nothing', () => {
    const { body } = issueFor({ ...base, outcome: null, merge: { ...merge, subject: 'Fix for @someone `x`' }, steps: {} })
    expect(body).toContain("`Fix for @someone 'x'`")
  })
})

describe('outputLines', () => {
  it('writes one line as is and several between a delimiter none of them holds', () => {
    const marks = ['robot_1', 'robot_2']
    expect(outputLines({ title: 'T', body: 'a\nrobot_1\nb' }, () => marks.shift()!)).toBe('title=T\nbody<<robot_2\na\nrobot_1\nb\nrobot_2\n')
  })
})
