// KAN-1171: which drive turned red, at which named step - what the robot's issue names
// (.github/workflows/drives.yml, support/robot.ts). The HTML record shows it to a person; this
// reporter writes it for the robot as a small JSON file in the results folder, where
// support/secretScan.ts, listed after it, reads it with the rest of the record.
//
// A named step is a drive's `step(...)` (support/drive.ts): a `test.step` at the top of the test.
// Only a test whose outcome was not the expected one counts as red: the harness's tests that expect
// a step or a sign-in to fail (`test.fail()`, harness/guard.harness.ts) are green when they do.

import { mkdirSync, writeFileSync } from 'node:fs'
import { basename, dirname } from 'node:path'
import type { FullResult, Reporter, TestCase, TestError, TestResult, TestStep } from '@playwright/test/reporter'

/** One red test: the drive's title, its file and project, and its first red named step (null when it
 * failed outside one - its set-up or tear-down, or the test's timeout between two steps). */
export type RedDrive = { drive: string; file: string; project: string; step: string | null }

/** What the file holds. `errors` counts the run's errors outside any test (a config that threw). */
export type DriveOutcome = { status: FullResult['status']; red: RedDrive[]; errors: number }

export default class Outcome implements Reporter {
  private readonly redSteps = new Map<string, string>()
  private readonly red: RedDrive[] = []
  private errors = 0

  constructor(private readonly options: { file: string }) {}

  printsToStdio(): boolean {
    return false
  }

  onStepEnd(test: TestCase, result: TestResult, step: TestStep): void {
    const key = `${test.id}#${result.retry}`
    if (step.category === 'test.step' && step.parent === undefined && step.error && !this.redSteps.has(key)) {
      this.redSteps.set(key, step.title)
    }
  }

  onTestEnd(test: TestCase, result: TestResult): void {
    if (result.status === test.expectedStatus) return
    this.red.push({
      drive: test.title,
      file: basename(test.location.file),
      project: test.parent.project()?.name ?? '',
      step: this.redSteps.get(`${test.id}#${result.retry}`) ?? null,
    })
  }

  onError(_error: TestError): void {
    this.errors += 1
  }

  onEnd(result: FullResult): void {
    const outcome: DriveOutcome = { status: result.status, red: this.red, errors: this.errors }
    mkdirSync(dirname(this.options.file), { recursive: true })
    writeFileSync(this.options.file, `${JSON.stringify(outcome, null, 2)}\n`)
  }
}
