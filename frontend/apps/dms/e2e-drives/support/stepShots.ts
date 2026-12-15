// KAN-1177: the nightly run on staging looks at every step's screenshot. The HTML record keeps them
// zipped and base64 inside index.html, where only a person clicking through the report sees them.
// This reporter writes them as plain files beside a list of the steps, once the run has ended:
//
//   e2e-drives/steps/steps.json                      the run: each drive, its result, its steps
//   e2e-drives/steps/<NN> <drive>/<MM> <step>.png    a named step's screenshot (support/drive.ts, step)
//   e2e-drives/steps/<NN> <drive>/failed-<k>.png     the screenshots Playwright takes of a red test
//   e2e-drives/steps/<NN> <drive>/extra-<k>.png      any other picture the test attached, so none is lost
//
// The folder is written afresh by each run and is not committed. It holds what the record holds, so
// support/secretScan.ts reads it too (it runs after this reporter).

import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { FullConfig, Reporter, TestCase, TestResult, TestStep } from '@playwright/test/reporter'
import { reportFolder } from './reportFolder'

export type StepEntry = {
  n: number
  title: string
  status: 'passed' | 'failed'
  /** The file, relative to the folder, or absent when the step failed before its screenshot. */
  screenshot?: string
  error?: string
}

export type DriveEntry = {
  n: number
  title: string
  project: string
  file: string
  status: TestResult['status']
  expected: TestCase['expectedStatus']
  seconds: number
  error?: string
  steps: StepEntry[]
  failureScreenshots: string[]
  /** Pictures no named step claims (one attached inside a nested step, say): written, never dropped. */
  extraScreenshots: string[]
}

export type StepsRecord = { origin: string; startedAt: string; status: string; drives: DriveEntry[] }

type Shot = { file: string; body: Buffer }

/** A name a file may carry on any system: no path separator or reserved character, at most 100
 * characters. */
export function fileName(text: string): string {
  const cleaned = text
    .replace(/[/\\:*?"<>|]/g, '-')
    .replace(/\s+/g, ' ')
    .trim()
  return cleaned.slice(0, 100).trim()
}

/** The first lines of an error, without the terminal's colour codes. */
export function shortError(message: string | undefined): string | undefined {
  if (message === undefined) return undefined
  // eslint-disable-next-line no-control-regex
  const plain = message.replace(/\u001b\[[0-9;]*m/g, '')
  return plain.split('\n').slice(0, 4).join('\n').trim()
}

/** One test's entry and the screenshots to write for it: the named steps (`test.step`, the drives'
 * `step`) in order, each with the screenshot attached under its title, the screenshots of a red
 * test, and any other picture it attached. `readPath` reads an attachment kept as a file. */
export function driveEntry(
  n: number,
  test: Pick<TestCase, 'title' | 'expectedStatus' | 'location'> & { projectName: string },
  result: Pick<TestResult, 'status' | 'duration' | 'errors' | 'attachments' | 'steps'>,
  readPath: (path: string) => Buffer,
): { entry: DriveEntry; shots: Shot[] } {
  const folder = `${String(n).padStart(2, '0')} ${fileName(test.title)}`
  const shots: Shot[] = []
  const named = result.attachments.filter((attachment) => attachment.contentType === 'image/png' && attachment.name !== 'screenshot')
  const steps: StepEntry[] = result.steps
    .filter((step: Pick<TestStep, 'category'>) => step.category === 'test.step')
    .map((step, index) => {
      const m = index + 1
      const at = named.findIndex((attachment) => attachment.name === step.title)
      const attachment = at >= 0 ? named.splice(at, 1)[0] : undefined
      const body = attachment?.body ?? (attachment?.path ? readPath(attachment.path) : undefined)
      const entry: StepEntry = { n: m, title: step.title, status: step.error ? 'failed' : 'passed' }
      if (body) {
        entry.screenshot = `${folder}/${String(m).padStart(2, '0')} ${fileName(step.title)}.png`
        shots.push({ file: entry.screenshot, body })
      }
      const error = shortError(step.error?.message)
      if (error) entry.error = error
      return entry
    })
  const failureScreenshots: string[] = []
  result.attachments
    .filter((attachment) => attachment.contentType === 'image/png' && attachment.name === 'screenshot')
    .forEach((attachment, index) => {
      const body = attachment.body ?? (attachment.path ? readPath(attachment.path) : undefined)
      if (!body) return
      const file = `${folder}/failed-${index + 1}.png`
      failureScreenshots.push(file)
      shots.push({ file, body })
    })
  const extraScreenshots: string[] = []
  named.forEach((attachment, index) => {
    const body = attachment.body ?? (attachment.path ? readPath(attachment.path) : undefined)
    if (!body) return
    const file = `${folder}/extra-${index + 1}.png`
    extraScreenshots.push(file)
    shots.push({ file, body })
  })
  const entry: DriveEntry = {
    n,
    title: test.title,
    project: test.projectName,
    file: test.location.file.split(/[/\\]/).slice(-1)[0] ?? '',
    status: result.status,
    expected: test.expectedStatus,
    seconds: Math.round(result.duration / 100) / 10,
    steps,
    failureScreenshots,
    extraScreenshots,
  }
  const error = shortError(result.errors[0]?.message)
  if (error) entry.error = error
  return { entry, shots }
}

export default class StepShots implements Reporter {
  private readonly drives: DriveEntry[] = []
  private readonly shots: Shot[] = []
  private origin = ''
  private readonly startedAt = new Date().toISOString()
  private folder: string

  constructor(private readonly options: { folder: string }) {
    this.folder = options.folder
  }

  printsToStdio(): boolean {
    return false
  }

  onBegin(config: FullConfig): void {
    this.folder = reportFolder(config, this.options.folder)
    const baseURL = config.projects[0]?.use.baseURL
    this.origin = typeof baseURL === 'string' ? baseURL : ''
  }

  onTestEnd(test: TestCase, result: TestResult): void {
    const { entry, shots } = driveEntry(
      this.drives.length + 1,
      { title: test.title, expectedStatus: test.expectedStatus, location: test.location, projectName: test.parent.project()?.name ?? '' },
      result,
      (path) => readFileSync(path),
    )
    this.drives.push(entry)
    this.shots.push(...shots)
  }

  onEnd(result: { status: string }): void {
    rmSync(this.folder, { recursive: true, force: true })
    for (const shot of this.shots) {
      const path = join(this.folder, shot.file)
      mkdirSync(join(path, '..'), { recursive: true })
      writeFileSync(path, shot.body)
    }
    const record: StepsRecord = { origin: this.origin, startedAt: this.startedAt, status: result.status, drives: this.drives }
    mkdirSync(this.folder, { recursive: true })
    writeFileSync(join(this.folder, 'steps.json'), `${JSON.stringify(record, null, 2)}\n`)
  }
}
