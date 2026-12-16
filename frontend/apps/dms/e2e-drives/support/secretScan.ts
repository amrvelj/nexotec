// KAN-1010 (review of PR-1, finding 1): a drive's record must never hold a password. Playwright names
// a typed value in its step titles (`Fill "…"`), and the HTML record keeps them - zipped and base64
// inside index.html, where no search of the files finds them; support/drive.ts therefore never
// types one. This reporter is the guard that cannot be forgotten. It reads what every report is
// made of while the run goes - each step's title and error, each test's errors, its attachments'
// names and text bodies - and, when the run has ended and the HTML reporter has written its
// files, the files of the record and the results as well. A run where one of the three passwords
// turns up fails: its record is not to be kept or published.

import { mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import type { FullConfig, Reporter, TestCase, TestError, TestResult, TestStep } from '@playwright/test/reporter'
import { reportFolder } from './reportFolder'
import { USERS } from './users'

/** The files under `folders` that hold one of `secrets`, as paths. Missing folders hold nothing. */
export function filesHolding(folders: string[], secrets: string[]): string[] {
  const needles = secrets.filter((secret) => secret.length > 0).map((secret) => Buffer.from(secret))
  if (needles.length === 0) return []
  const found: string[] = []
  const visit = (path: string): void => {
    let stats
    try {
      stats = statSync(path)
    } catch {
      return
    }
    if (stats.isDirectory()) {
      for (const name of readdirSync(path)) visit(join(path, name))
      return
    }
    const bytes = readFileSync(path)
    if (needles.some((needle) => bytes.includes(needle))) found.push(path)
  }
  for (const folder of folders) visit(folder)
  return found
}

/** Whether any of `texts` holds one of `secrets`. */
export function holdsSecret(texts: Array<string | undefined>, secrets: string[]): boolean {
  const needles = secrets.filter((secret) => secret.length > 0)
  return texts.some((text) => text !== undefined && needles.some((needle) => text.includes(needle)))
}

/** The three passwords of this environment (unset ones left out). */
export function drivePasswords(env: Record<string, string | undefined>): string[] {
  return Object.values(USERS)
    .map((user) => env[user.passwordVariable] ?? '')
    .filter((value) => value.length > 0)
}

export default class SecretScan implements Reporter {
  private readonly secrets = drivePasswords(process.env)
  private readonly leaks: string[] = []
  private folders: string[]
  private verdictFile: string | undefined

  // `verdictFile` (KAN-1171): where the scan writes whether the record is clean, once it has read it -
  // `{"clean": true}` or `{"clean": false}`, never what it found. The robot (support/robot.ts) reads it
  // after the exit code: a run whose exit code is not 0 may be a red drive or a password in the
  // record, and only a clean record is uploaded. It is removed when a run begins, so a run that ends
  // before the scan leaves none. Resolved against the config file's folder, as the folders are.
  constructor(private readonly options: { folders: string[]; verdictFile?: string }) {
    this.folders = options.folders
    this.verdictFile = options.verdictFile
  }

  onBegin(config: FullConfig): void {
    this.folders = this.options.folders.map((folder) => reportFolder(config, folder))
    this.verdictFile = this.options.verdictFile && reportFolder(config, this.options.verdictFile)
    if (this.verdictFile) rmSync(this.verdictFile, { force: true })
  }

  printsToStdio(): boolean {
    return false
  }

  onStepEnd(test: TestCase, _result: TestResult, step: TestStep): void {
    if (holdsSecret([step.title, step.error?.message, step.error?.stack], this.secrets)) {
      this.leaks.push(`a step of «${test.title}»`)
    }
  }

  // An error outside any test (a worker that died, a config that threw) is in the record too.
  onError(error: TestError): void {
    if (holdsSecret([error.message, error.stack, error.value], this.secrets)) this.leaks.push('an error of the run')
  }

  onTestEnd(test: TestCase, result: TestResult): void {
    const texts = [
      ...result.errors.flatMap((error) => [error.message, error.stack, error.value]),
      ...result.attachments.flatMap((attachment) => [
        attachment.name,
        attachment.body && attachment.contentType.startsWith('text/') ? attachment.body.toString('utf8') : undefined,
      ]),
      ...result.stdout.map(String),
      ...result.stderr.map(String),
    ]
    if (holdsSecret(texts, this.secrets)) this.leaks.push(`the result of «${test.title}»`)
  }

  // Reporters end one after the other, in the order of the config: listed after the HTML reporter,
  // this one runs once the record is written. Its answer sets the run's status, and with it the exit
  // code - not the record, which was written before and may still show the tests green. Whatever
  // keeps or publishes a record (the robot after each merge, KAN-1171, and the nightly run, KAN-1177)
  // reads the exit code first, then the verdict file or this message.
  async onEnd(): Promise<{ status: 'failed' } | undefined> {
    const leaks = [...this.leaks, ...filesHolding(this.folders, this.secrets)]
    if (this.verdictFile) {
      mkdirSync(dirname(this.verdictFile), { recursive: true })
      writeFileSync(this.verdictFile, `${JSON.stringify({ clean: leaks.length === 0 })}\n`)
    }
    if (leaks.length === 0) return undefined
    console.error(
      `A password of the test Betrieb is in this run's record (${leaks.join('; ')}). ` +
        'Delete e2e-drives/record, e2e-drives/results and e2e-drives/steps; do not keep or publish them.',
    )
    return { status: 'failed' }
  }
}
