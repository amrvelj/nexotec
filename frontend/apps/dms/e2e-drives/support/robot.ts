// KAN-1171 (ADR-367): the robot that runs the recorded test drives after every deploy of main to
// staging - .github/workflows/drives.yml calls it, one command per step:
//
//   node e2e-drives/support/robot.ts secrets        the three passwords are set (names a missing one)
//   node e2e-drives/support/robot.ts wait <sha>     until staging's /v1/healthz names <sha> steadily (30 minutes at most)
//   node e2e-drives/support/robot.ts prepare        the Geschäftsführer delivers the pending events
//   node e2e-drives/support/robot.ts verdict <code> the run's exit code first, then the secret scan's verdict
//   node e2e-drives/support/robot.ts reset          the Geschäftsführer asks for the test Betrieb's reset
//   node e2e-drives/support/robot.ts issue          the title and body of the issue a red run opens
//
// Node runs this file as it is (it strips the types), so it imports its siblings with `.ts` and
// nothing but Node's own modules: the robot needs no install of its own. It talks to the API as the
// screens do, never through a browser, and reaches only the drives' own target (support/target.ts,
// DRIVE_BASE_URL). It prints no password and no session; a command that stops writes a one-line
// reason, which names a variable, never a value.
//
// The reset (KAN-962 PR-7) is carried out by the seed at the next deploy of staging. So a run asks
// for it at its end, and the next merge's deploy gives the next run a fresh test Betrieb; a run
// without a deploy before it (a dispatch) finds the Betrieb as the last run left it, which the
// drives are written for (support/records.ts). The seed makes a new Betrieb's starting sets arrive
// with the next delivery of events (scripts/seed_test_betrieb.py), so `prepare` delivers them before
// the drives: the drain on demand the test Betrieb's Geschäftsführer may start (KAN-962 D2,
// ADR-263). A drive that needs events delivered between two of its steps clicks «Ereignisse
// zustellen» as that person would; it calls no API itself.

import { randomUUID } from 'node:crypto'
import { appendFileSync, readFileSync, rmSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import type { DriveOutcome } from './outcome.ts'
import { resolveTarget } from './target.ts'
import { passwordOf, USERS, type DriveUser } from './users.ts'

type Env = Record<string, string | undefined>
type Fetch = typeof fetch
type Report = (line: string) => void

/** The drives' folder: the record, the results and the secret scan's verdict are under it. */
const DRIVES_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '..')
export const PATHS = {
  record: join(DRIVES_DIR, 'record'),
  results: join(DRIVES_DIR, 'results'),
  // The steps' screenshots as files (KAN-1177, support/stepShots.ts): read by the nightly run, never uploaded.
  steps: join(DRIVES_DIR, 'steps'),
  outcome: join(DRIVES_DIR, 'results', 'outcome.json'),
  verdict: join(DRIVES_DIR, 'secret-scan.json'),
}

/** scripts/seed_test_betrieb.py's name for the test Betrieb. */
export const LEGAL_NAME = 'Claude Testgarage AG'
const SESSION_COOKIE = 'dms_session'
const FULL_SHA = /^[0-9a-f]{40}$/
// Render builds, stops the old instance (staging's disk serves one at a time), migrates and seeds
// before the new one serves: the bound scripts/staging_test_betrieb_run.py waits for a deploy too.
export const WAIT_DEADLINE_MS = 30 * 60_000
export const WAIT_POLL_MS = 30_000
// KAN-1840: for a few seconds after the switch Render's routing still answers 502 between two good
// answers (three runs in December 2026, 0.7 to 0.9 s after the first good one; where the app's log was
// read, over within 3 s). So one good answer is not enough: five in a row, five seconds apart, are 20
// quiet seconds, several times what was seen, and cost a run no more than that.
export const STEADY_LOOKS = 5
export const STEADY_POLL_MS = 5_000
// KAN-1840: the answers of a router without an instance behind it. A request that got one is sent
// again after each of these pauses (30 seconds in all), then the robot stops as for any other answer.
const PASSING_STATUSES = new Set([502, 503, 504])
export const REPEAT_PAUSES_MS = [5_000, 10_000, 15_000]
const LOGIN = '/v1/auth/login'
const DRAIN = '/v1/platform/outbox/drain'
const RESET = '/v1/platform/test-dealership/reset'
// The writes that may be sent again although the server may have carried the first one out:
// - the sign-in: a second session beside a lost one that ends by itself; only a wrong password counts;
// - the reset: asking again answers the open request (dealership_reset.py::request_reset).
// Not the drain: it would deliver nothing twice, but while the first is still at work a second finds
// nothing due and says so, and the drives would start before their events are delivered.
const REPEATABLE_WRITES = new Set([LOGIN, RESET])
const DELIVERY_ROUNDS = 20
const REQUEST_TIMEOUT_MS = 60_000

/** A step that did not pass: its message names the step and the server's answer, never a secret. */
export class RobotStop extends Error {}

// --- the passwords ----------------------------------------------------------------------------------

/** The password variables that are not set, by name. */
export function missingPasswords(env: Env): string[] {
  return Object.values(USERS)
    .map((user) => user.passwordVariable)
    .filter((variable) => !env[variable])
}

// --- waiting for the merge --------------------------------------------------------------------------

/** What staging answered at one look: the commit it names, an answer without one, or no answer. */
export type Look = { kind: 'commit'; commit: string } | { kind: 'unnamed' } | { kind: 'silent'; why: string }

/** One look at staging's /v1/healthz (app/platform/health.py names the commit Render deployed). */
export async function lookAtStaging(origin: string, fetchFn: Fetch = fetch): Promise<Look> {
  let response: Response
  try {
    response = await fetchFn(`${origin}/v1/healthz`, { cache: 'no-store', signal: AbortSignal.timeout(20_000) })
  } catch (error) {
    return { kind: 'silent', why: `no answer (${errorName(error)})` }
  }
  if (!response.ok) return { kind: 'silent', why: `it answered ${response.status}` }
  let body: unknown
  try {
    body = await response.json()
  } catch {
    return { kind: 'silent', why: 'an answer without JSON' }
  }
  const commit = isRecord(body) && typeof body.commit === 'string' ? body.commit : ''
  return FULL_SHA.test(commit) ? { kind: 'commit', commit } : { kind: 'unnamed' }
}

export function described(look: Look): string {
  if (look.kind === 'commit') return `staging serves ${short(look.commit)}`
  if (look.kind === 'unnamed') return 'staging answers without naming its commit'
  return `staging gives no answer (${look.why})`
}

export type Clock = { now: () => number; sleep: (ms: number) => Promise<void> }

const realClock: Clock = { now: () => Date.now(), sleep: (ms) => new Promise((done) => setTimeout(done, ms)) }

type WaitOptions = { clock?: Clock; deadlineMs?: number; pollMs?: number; steadyLooks?: number; steadyPollMs?: number }

/** Looks every `pollMs` until staging names `sha`, then every `steadyPollMs` until it has named it
 * `steadyLooks` times in a row; any other answer in between starts the count again (KAN-1840).
 * RobotStop when that has not happened within `deadlineMs`. Reports what it sees when that changes,
 * so the log shows the deploy's course in a few lines. */
export async function waitForCommit(
  sha: string,
  look: () => Promise<Look>,
  report: Report,
  {
    clock = realClock,
    deadlineMs = WAIT_DEADLINE_MS,
    pollMs = WAIT_POLL_MS,
    steadyLooks = STEADY_LOOKS,
    steadyPollMs = STEADY_POLL_MS,
  }: WaitOptions = {},
): Promise<void> {
  if (!FULL_SHA.test(sha)) throw new RobotStop('Waiting for the merge: no full commit SHA was given.')
  const deadline = clock.now() + deadlineMs
  let seen = ''
  let steady = 0
  for (;;) {
    const found = await look()
    steady = found.kind === 'commit' && found.commit === sha ? steady + 1 : 0
    if (steady >= steadyLooks) {
      report(`Staging serves ${short(sha)} (${steady} looks in a row).`)
      return
    }
    if (described(found) !== seen) {
      seen = described(found)
      report(`Waiting for ${short(sha)}: ${seen}${steady > 0 ? `; going on after ${steadyLooks} such looks in a row` : ''}.`)
    }
    const pause = steady > 0 ? steadyPollMs : pollMs
    if (clock.now() + pause > deadline) {
      const minutes = Math.round(deadlineMs / 60_000)
      if (steady > 0) {
        throw new RobotStop(
          `Staging did not serve ${short(sha)} steadily within ${minutes} minutes: it named it at the last ${steady} of the ` +
            `${steadyLooks} looks in a row the robot asks for. Render's log for dms-staging says why.`,
        )
      }
      const unnamed =
        found.kind === 'unnamed'
          ? ' Its /v1/healthz names the commit only where Render sets RENDER_GIT_COMMIT (app/platform/health.py).'
          : ''
      throw new RobotStop(
        `Staging did not serve ${short(sha)} within ${minutes} minutes: at the last look ${seen}.` +
          `${unnamed} A deploy of main that failed, or that Render skipped? Render's log for dms-staging says why.`,
      )
    }
    await clock.sleep(pause)
  }
}

// --- the API, as the screens call it ----------------------------------------------------------------

/** A signed-in user: the session cookie (never printed) and what /v1/auth/me answered. */
export type Session = { cookie: string; me: Record<string, unknown> }

export class StagingApi {
  readonly origin: string
  readonly fetchFn: Fetch
  readonly report: Report
  readonly clock: Clock

  constructor(origin: string, fetchFn: Fetch = fetch, report: Report = console.log, clock: Clock = realClock) {
    this.origin = origin
    this.fetchFn = fetchFn
    this.report = report
    this.clock = clock
  }

  async signIn(user: DriveUser, password: string): Promise<Session> {
    const step = `Signing in as the ${user}`
    const response = await this.send(step, 'POST', LOGIN, {
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ email: USERS[user].email, password }),
    })
    if (response.status === 401) {
      throw new RobotStop(
        `${step}: the server refused the sign-in (401). Is ${USERS[user].passwordVariable} the password ` +
          "Render's dms-staging holds (scripts/seed_test_betrieb.py sets it at every deploy)?",
      )
    }
    if (response.status !== 200) throw new RobotStop(`${step}: the server answered ${response.status}${await reasonOf(response)}.`)
    const cookie = sessionCookie(response.headers.getSetCookie())
    if (!cookie) throw new RobotStop(`${step}: the server set no session.`)
    const session: Session = { cookie, me: {} }
    session.me = asRecord(await this.call(`${step}: reading the session`, 'GET', '/v1/auth/me', session))
    return session
  }

  /** One call of a signed-in user; RobotStop unless the server answers `expected`. */
  async call(step: string, method: string, path: string, session: Session, expected = 200): Promise<unknown> {
    const response = await this.send(step, method, path, {
      headers: { cookie: `${SESSION_COOKIE}=${session.cookie}`, 'content-type': 'application/json' },
      body: method === 'GET' ? undefined : '{}',
    })
    if (response.status !== expected) throw new RobotStop(`${step}: the server answered ${response.status}${await reasonOf(response)}.`)
    const text = await response.text()
    try {
      return text ? JSON.parse(text) : null
    } catch {
      throw new RobotStop(`${step}: the server answered ${response.status} without JSON.`)
    }
  }

  /** One request; sent again after a pause while a passing 502, 503 or 504 answers it (KAN-1840), a
   * write only when REPEATABLE_WRITES says why that is harmless. No answer at all is not repeated. */
  private async send(step: string, method: string, path: string, init: RequestInit): Promise<Response> {
    const pauses = method === 'GET' || REPEATABLE_WRITES.has(path) ? REPEAT_PAUSES_MS : []
    for (const [at, pause] of pauses.entries()) {
      const response = await this.sendOnce(step, method, path, init)
      if (!PASSING_STATUSES.has(response.status)) return response
      this.report(`${step}: the server answered ${response.status}; trying again in ${pause / 1000} s (${at + 1} of ${pauses.length}).`)
      await this.clock.sleep(pause)
    }
    return this.sendOnce(step, method, path, init)
  }

  private async sendOnce(step: string, method: string, path: string, init: RequestInit): Promise<Response> {
    try {
      return await this.fetchFn(`${this.origin}${path}`, {
        ...init,
        method,
        redirect: 'manual',
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      })
    } catch (error) {
      // The error's text may hold the URL: only its kind is named.
      throw new RobotStop(`${step}: no answer from staging (${errorName(error)}).`)
    }
  }
}

/** The session cookie's value among a response's Set-Cookie headers. */
export function sessionCookie(setCookies: string[]): string | null {
  for (const header of setCookies) {
    const [pair] = header.split(';')
    const at = pair.indexOf('=')
    if (at > 0 && pair.slice(0, at).trim() === SESSION_COOKIE) {
      const value = pair.slice(at + 1).trim()
      if (value) return value
    }
  }
  return null
}

async function reasonOf(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    const error = isRecord(body) && isRecord(body.error) ? body.error : null
    const details = error && isRecord(error.details) ? error.details : null
    const reason = (details && typeof details.reason === 'string' && details.reason) || (error && typeof error.code === 'string' && error.code)
    return reason ? ` (${reason})` : ''
  } catch {
    return ''
  }
}

/** The Geschäftsführer's session, checked: in the test Betrieb, trading, and allowed to deliver. */
async function signInManager(api: StagingApi, env: Env): Promise<Session> {
  const password = passwordOf('manager', env)
  if (password instanceof Error) throw new RobotStop(password.message)
  const session = await api.signIn('manager', password)
  const business = isRecord(session.me.activeDealership) ? session.me.activeDealership : {}
  if (business.legalName !== LEGAL_NAME) throw new RobotStop(`The Geschäftsführer's business is not «${LEGAL_NAME}».`)
  if (business.status !== 'active') throw new RobotStop(`«${LEGAL_NAME}» is not trading (status ${String(business.status)}).`)
  if (session.me.mayDeliverEventsOnDemand !== true) {
    throw new RobotStop(`The Geschäftsführer of «${LEGAL_NAME}» may not deliver events on demand: is it still marked as Nexotec's test Betrieb?`)
  }
  return session
}

/** Before the drives: the Geschäftsführer delivers the pending events, until none is due. */
export async function prepare(api: StagingApi, env: Env, report: Report): Promise<void> {
  const manager = await signInManager(api, env)
  let published = 0
  for (let round = 0; round < DELIVERY_ROUNDS; round += 1) {
    const answer = asRecord(await api.call('Delivering the pending events', 'POST', DRAIN, manager))
    published += Number(answer.published ?? 0)
    if (answer.morePending !== true) {
      report(`The Geschäftsführer of «${LEGAL_NAME}» delivered the pending events (${published}).`)
      return
    }
  }
  throw new RobotStop(`Delivering the pending events: still more pending after ${DELIVERY_ROUNDS} deliveries.`)
}

/** After the drives: the Geschäftsführer asks for the reset, which the next deploy carries out. */
export async function askForReset(api: StagingApi, env: Env, report: Report): Promise<void> {
  const manager = await signInManager(api, env)
  await api.call('Asking for the reset', 'POST', RESET, manager, 202)
  report(`The Geschäftsführer asked for the reset of «${LEGAL_NAME}»: the next deploy of staging carries it out.`)
}

// --- the verdict ------------------------------------------------------------------------------------

/** green: passed, record clean · red: a drive failed, record clean · leak: the record holds a password
 * · unfinished: the run ended before its secret scan (or its step was stopped). */
export type DrivesVerdict = 'green' | 'red' | 'leak' | 'unfinished'

/** ADR-367 (5): the exit code first - the record was written before the scan and may show green -
 * then the scan's verdict, which tells a red drive (exit code 1, clean) from a password in the
 * record (exit code 1, not clean). */
export function judge(exitCode: string | undefined, scan: { clean: boolean } | null): DrivesVerdict {
  const code = (exitCode ?? '').trim()
  if (!/^\d+$/.test(code)) return 'unfinished'
  if (scan === null) return 'unfinished'
  if (!scan.clean) return 'leak'
  return code === '0' ? 'green' : 'red'
}

/** Only a clean record of a red run is kept (Anto, 2026-12-16, option B on KAN-1171): it is there to
 * find out why a drive is red, and a green run leaves nothing on the public repository. */
export function mayUpload(verdict: DrivesVerdict): boolean {
  return verdict === 'red'
}

export function readScan(file: string): { clean: boolean } | null {
  try {
    const parsed: unknown = JSON.parse(readFileSync(file, 'utf8'))
    return isRecord(parsed) && typeof parsed.clean === 'boolean' ? { clean: parsed.clean } : null
  } catch {
    return null
  }
}

export function readOutcome(file: string): DriveOutcome | null {
  try {
    const parsed: unknown = JSON.parse(readFileSync(file, 'utf8'))
    return isRecord(parsed) && Array.isArray(parsed.red) ? (parsed as DriveOutcome) : null
  } catch {
    return null
  }
}

// --- the issue --------------------------------------------------------------------------------------

/** A step of the robot's job as `toJSON(steps)` gives it. */
export type StepState = { outcome?: string; outputs?: Record<string, string> }
export type Merge = { sha: string; subject: string; repoUrl: string }
export type IssueInput = {
  steps: Record<string, StepState>
  outcome: DriveOutcome | null
  merge: Merge
  runUrl: string
  day: string
  artifact: string
}

// The robot's steps in the order they run (the workflow's step ids).
const STAGES = ['secrets', 'wait', 'prepare', 'verdict', 'reset'] as const

/** The title and body of the issue a red run opens (or comments on). It names the drive, its step
 * and the merge; never an error's text - the repository is public for now, and the run's log and
 * record hold the error. */
export function issueFor(input: IssueInput): { title: string; body: string } {
  const { steps, merge, day } = input
  const sha7 = short(merge.sha)
  const failed = STAGES.filter((stage) => steps[stage]?.outcome === 'failure')
  const first = failed[0]
  const reason = (first && steps[first]?.outputs?.reason) || ''
  const verdict = steps.verdict?.outputs?.verdict as DrivesVerdict | undefined

  let title: string
  let detail: string[]
  if (first === 'secrets') {
    title = `Test drives did not run ${day}: repository secrets not set`
    detail = [
      reason,
      'Anto sets them in GitHub (Settings › Secrets and variables › Actions › New repository secret), with the values Render\'s dms-staging holds.',
    ]
  } else if (first === 'wait') {
    title = `Test drives did not run ${day}: staging did not serve ${sha7}`
    detail = [reason]
  } else if (first === 'prepare') {
    title = `Test drives did not run ${day} on ${sha7}: the test Betrieb was not ready`
    detail = [reason]
  } else if (first === 'verdict' && verdict === 'leak') {
    title = `Test drives ${day} on ${sha7}: a password was in the record (deleted, not uploaded)`
    detail = [
      "The drives' secret scan (support/secretScan.ts) found a password of the test Betrieb in the record. The record and the results were deleted on the runner and not uploaded; the run's log names where the scan found it (never the value).",
      'Change the three passwords (Render\'s dms-staging and the repository secrets) before anything else.',
    ]
  } else if (first === 'verdict' && verdict === 'red') {
    const red = input.outcome?.red ?? []
    const named = red[0]
    title = named
      ? `Test drives red ${day} on ${sha7}: «${named.drive}» at ${stepOf(named.step)}${red.length > 1 ? ` (+${red.length - 1} more)` : ''}`
      : `Test drives red ${day} on ${sha7}: the run failed outside any drive`
    detail = red.length
      ? red.map((drive) => `- «${drive.drive}» (${drive.file}, project «${drive.project}») - red at ${stepOf(drive.step)}.`)
      : ['No drive is red: the run itself failed (its log says why).']
    detail.push('', `The record (HTML report and screenshots) is the run's artifact \`${input.artifact}\`: \`npx playwright show-report <folder>\`. The error is in the run's log and in the record.`)
  } else if (first === 'verdict') {
    title = `Test drives ${day} on ${sha7}: the run ended before its secret scan (record deleted)`
    detail = ["The drives' run stopped before support/secretScan.ts could read its record (a timeout, or a crash), so the record was deleted unread. The run's log says where it stopped."]
  } else if (first === 'reset') {
    title = `Test drives ${day} on ${sha7}: the reset of the test Betrieb was not asked for`
    detail = [reason, 'The drives were green. The next run finds the test Betrieb as this one left it, which the drives are written for; the reset after it is asked for again.']
  } else {
    title = `Test drives red ${day} on ${sha7}: the robot's job failed before the drives`
    detail = ["A set-up step of the job failed (the checkout, the install or the browser's): the run's log says which."]
  }
  const also = failed.slice(1)
  if (also.length) detail.push(`Also failed: ${also.join(', ')}.`)

  const pr = pullRequestOf(merge.subject)
  const body = [
    `The test drives on staging after the merge of \`${merge.subject.replaceAll('`', "'")}\` (${merge.repoUrl}/commit/${merge.sha}${pr ? `, PR #${pr}` : ''}) did not pass.`,
    '',
    ...detail.filter((line, at) => line.length > 0 || (at > 0 && detail[at - 1].length > 0)),
    '',
    `Run: ${input.runUrl}`,
    '',
    'The drives run after every deploy of main to staging (drives.yml, KAN-1171, ADR-367); they are not a merge gate (Route B), so this may be the first word of the break. File a Bug ticket on the Kanban board naming the drive and the step, fix it on a branch, and close this issue once a run of drives.yml is green again.',
  ].join('\n')
  return { title, body }
}

function stepOf(step: string | null): string {
  return step === null ? 'no named step (its set-up, its tear-down, or its timeout between two steps)' : `the step «${step}»`
}

/** The pull request a merge commit names: «Merge pull request #12 from …» or a squash's «Title (#12)». */
export function pullRequestOf(subject: string): string | null {
  const match = /^Merge pull request #(\d+)\b/.exec(subject) ?? /\(#(\d+)\)\s*$/.exec(subject)
  return match ? match[1] : null
}

// --- GitHub's step outputs --------------------------------------------------------------------------

/** `name=value` lines for $GITHUB_OUTPUT; a value of several lines between delimiters no value holds. */
export function outputLines(values: Record<string, string>, delimiter: () => string = () => `robot_${randomUUID()}`): string {
  return Object.entries(values)
    .map(([name, value]) => {
      if (!value.includes('\n')) return `${name}=${value}\n`
      let mark = delimiter()
      while (value.includes(mark)) mark = delimiter()
      return `${name}<<${mark}\n${value}\n${mark}\n`
    })
    .join('')
}

function setOutputs(env: Env, values: Record<string, string>): void {
  if (env.GITHUB_OUTPUT) appendFileSync(env.GITHUB_OUTPUT, outputLines(values))
}

// --- the command line -------------------------------------------------------------------------------

export async function main(argv: string[], env: Env, report: Report = console.log): Promise<number> {
  const [command, argument] = argv
  try {
    const target = resolveTarget(env.DRIVE_BASE_URL)
    if (target instanceof Error) throw new RobotStop(target.message)
    const api = new StagingApi(target.origin, fetch, report)
    switch (command) {
      case 'secrets': {
        const missing = missingPasswords(env)
        if (missing.length) throw new RobotStop(`Not set: ${missing.join(', ')} (repository secrets the drives sign in with).`)
        report('The three passwords of the test Betrieb are set.')
        return 0
      }
      case 'wait':
        await waitForCommit(argument ?? '', () => lookAtStaging(target.origin), report)
        return 0
      case 'prepare':
        await prepare(api, env, report)
        return 0
      case 'reset':
        await askForReset(api, env, report)
        return 0
      case 'verdict': {
        const verdict = judge(argument, readScan(PATHS.verdict))
        setOutputs(env, { verdict, upload: String(mayUpload(verdict)) })
        if (!mayUpload(verdict)) {
          // Not read by anyone: a record that is not kept (green, or one that may hold a password) is
          // not left on the runner either.
          rmSync(PATHS.record, { recursive: true, force: true })
          rmSync(PATHS.results, { recursive: true, force: true })
          rmSync(PATHS.steps, { recursive: true, force: true })
        }
        const said: Record<DrivesVerdict, string> = {
          green: 'The drives passed: their record is not kept (only a red run keeps one).',
          red: 'A drive is red; the record holds no password: it is kept.',
          leak: 'A password of the test Betrieb is in the record: it is deleted, not kept.',
          unfinished: 'The run ended before its secret scan: its record is deleted, not kept.',
        }
        report(`Exit code ${argument?.trim() || '(none)'}. ${said[verdict]}`)
        return verdict === 'green' ? 0 : 1
      }
      case 'issue': {
        const steps = JSON.parse(env.ROBOT_STEPS || '{}') as Record<string, StepState>
        const { title, body } = issueFor({
          steps,
          outcome: readOutcome(PATHS.outcome),
          merge: { sha: env.GITHUB_SHA ?? '', subject: env.MERGE_SUBJECT ?? '', repoUrl: `${env.GITHUB_SERVER_URL}/${env.GITHUB_REPOSITORY}` },
          runUrl: `${env.GITHUB_SERVER_URL}/${env.GITHUB_REPOSITORY}/actions/runs/${env.GITHUB_RUN_ID}`,
          day: new Date().toISOString().slice(0, 10),
          artifact: env.ROBOT_ARTIFACT ?? '',
        })
        setOutputs(env, { title, body })
        report(title)
        return 0
      }
      default:
        throw new RobotStop(`Unknown command «${command ?? ''}»: secrets, wait, prepare, verdict, reset or issue.`)
    }
  } catch (error) {
    if (!(error instanceof RobotStop)) throw error
    console.error(`The robot stopped. ${error.message}`)
    setOutputs(env, { reason: error.message })
    return 1
  }
}

// --- small helpers ----------------------------------------------------------------------------------

function short(sha: string): string {
  return sha.slice(0, 7)
}

function errorName(error: unknown): string {
  return error instanceof Error ? error.name : 'an error'
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asRecord(value: unknown): Record<string, unknown> {
  return isRecord(value) ? value : {}
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  process.exitCode = await main(process.argv.slice(2), process.env)
}
