import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { reportFolder } from './reportFolder'
import StepShots, { driveEntry, fileName, shortError } from './stepShots'

// KAN-1177: the nightly run reads each step's screenshot as a file, beside a list of the steps.

const png = (text: string) => Buffer.from(`png:${text}`)
const location = { file: '/repo/frontend/apps/dms/e2e-drives/drives/sales-offer-to-invoice.drive.ts', line: 1, column: 1 }

function step(title: string, category = 'test.step', message?: string) {
  return { title, category, error: message ? { message } : undefined } as never
}

describe('fileName', () => {
  it('keeps the German sentence and drops what a file name cannot carry', () => {
    expect(fileName('Er erstellt den Vertrag: Kontakt, Fahrzeug und Preis')).toBe('Er erstellt den Vertrag- Kontakt, Fahrzeug und Preis')
    expect(fileName('Ein Werkstatttag: vom Auftrag bis «Rechnungsbereit»')).toBe('Ein Werkstatttag- vom Auftrag bis «Rechnungsbereit»')
    expect(fileName('a/b\\c  d')).toBe('a-b-c d')
    expect(fileName('x'.repeat(150))).toHaveLength(100)
  })
})

describe('shortError', () => {
  it('keeps the first four lines without colour codes', () => {
    expect(shortError('\u001b[31mError:\u001b[39m one\ntwo\nthree\nfour\nfive')).toBe('Error: one\ntwo\nthree\nfour')
    expect(shortError(undefined)).toBeUndefined()
  })
})

describe('driveEntry', () => {
  it('pairs each named step with its screenshot, in order, and keeps the screenshots of a red test', () => {
    const { entry, shots } = driveEntry(
      2,
      { title: 'Ein Verkauf: aus der Offerte', expectedStatus: 'passed', location, projectName: 'drives' },
      {
        status: 'failed',
        duration: 17_140,
        errors: [{ message: 'Error: Laura Muster hat keine offene Offerte mehr' }],
        steps: [
          step('Before Hooks', 'hook'),
          step('Der Verkaufsberater meldet sich an'),
          step('Er öffnet die offene Offerte', 'test.step', 'Error: Laura Muster hat keine offene Offerte mehr'),
          step('After Hooks', 'hook'),
        ],
        attachments: [
          { name: 'Der Verkaufsberater meldet sich an', contentType: 'image/png', body: png('1') },
          { name: 'screenshot', contentType: 'image/png', path: '/results/test-failed-1.png' },
        ],
      },
      (path) => png(path),
    )
    expect(entry).toEqual({
      n: 2,
      title: 'Ein Verkauf: aus der Offerte',
      project: 'drives',
      file: 'sales-offer-to-invoice.drive.ts',
      status: 'failed',
      expected: 'passed',
      seconds: 17.1,
      error: 'Error: Laura Muster hat keine offene Offerte mehr',
      steps: [
        { n: 1, title: 'Der Verkaufsberater meldet sich an', status: 'passed', screenshot: '02 Ein Verkauf- aus der Offerte/01 Der Verkaufsberater meldet sich an.png' },
        { n: 2, title: 'Er öffnet die offene Offerte', status: 'failed', error: 'Error: Laura Muster hat keine offene Offerte mehr' },
      ],
      failureScreenshots: ['02 Ein Verkauf- aus der Offerte/failed-1.png'],
      extraScreenshots: [],
    })
    expect(shots.map((shot) => [shot.file, shot.body.toString()])).toEqual([
      ['02 Ein Verkauf- aus der Offerte/01 Der Verkaufsberater meldet sich an.png', 'png:1'],
      ['02 Ein Verkauf- aus der Offerte/failed-1.png', 'png:/results/test-failed-1.png'],
    ])
  })

  it('gives two steps of the same title each their own screenshot', () => {
    const { entry } = driveEntry(
      1,
      { title: 'Tag', expectedStatus: 'passed', location, projectName: 'drives' },
      {
        status: 'passed',
        duration: 1000,
        errors: [],
        steps: [step('Er lädt neu'), step('Er lädt neu')],
        attachments: [
          { name: 'Er lädt neu', contentType: 'image/png', body: png('a') },
          { name: 'Er lädt neu', contentType: 'image/png', body: png('b') },
        ],
      },
      () => Buffer.alloc(0),
    )
    expect(entry.steps.map((s) => s.screenshot)).toEqual(['01 Tag/01 Er lädt neu.png', '01 Tag/02 Er lädt neu.png'])
  })

  it('writes a picture no named step claims as an extra one, never drops it (review 1, F7)', () => {
    // A step nested inside another is not among the test's top-level steps: its picture has no step to go with.
    const { entry, shots } = driveEntry(
      1,
      { title: 'Tag', expectedStatus: 'passed', location, projectName: 'drives' },
      {
        status: 'passed',
        duration: 1000,
        errors: [],
        steps: [step('Er meldet sich an')],
        attachments: [
          { name: 'Er meldet sich an', contentType: 'image/png', body: png('a') },
          { name: 'Ein Schritt in einem Schritt', contentType: 'image/png', body: png('b') },
          { name: 'Notiz', contentType: 'text/plain', body: Buffer.from('kein Bild') },
        ],
      },
      () => Buffer.alloc(0),
    )
    expect(entry.steps.map((s) => s.screenshot)).toEqual(['01 Tag/01 Er meldet sich an.png'])
    expect(entry.extraScreenshots).toEqual(['01 Tag/extra-1.png'])
    expect(shots.map((shot) => [shot.file, shot.body.toString()])).toEqual([
      ['01 Tag/01 Er meldet sich an.png', 'png:a'],
      ['01 Tag/extra-1.png', 'png:b'],
    ])
  })
})

describe('reportFolder', () => {
  it('resolves a folder against the config file, not the directory the run started from (review 1, F9)', () => {
    expect(reportFolder({ configFile: '/repo/frontend/apps/dms/playwright.drives.config.ts' }, './e2e-drives/steps')).toBe(
      '/repo/frontend/apps/dms/e2e-drives/steps',
    )
    expect(reportFolder({ configFile: '/repo/a/config.ts' }, '/abs/steps')).toBe('/abs/steps')
  })
})

describe('StepShots', () => {
  it('writes the screenshots and steps.json afresh at the end of the run', () => {
    const root = mkdtempSync(join(tmpdir(), 'drive-steps-'))
    const folder = join(root, 'steps')
    const configFile = join(root, 'playwright.drives.config.ts')
    const reporter = new StepShots({ folder: './steps' })
    writeFileSync(join(root, 'keep.txt'), 'outside')
    reporter.onBegin({ configFile, projects: [{ use: { baseURL: 'https://dms-staging-tb9w.onrender.com' } }] } as never)
    reporter.onTestEnd(
      { title: 'Tag', expectedStatus: 'passed', location, parent: { project: () => ({ name: 'drives' }) } } as never,
      { status: 'passed', duration: 2000, errors: [], steps: [step('Er meldet sich an')], attachments: [{ name: 'Er meldet sich an', contentType: 'image/png', body: png('x') }] } as never,
    )
    reporter.onEnd({ status: 'passed' })
    expect(readFileSync(join(folder, '01 Tag', '01 Er meldet sich an.png')).toString()).toBe('png:x')
    const record = JSON.parse(readFileSync(join(folder, 'steps.json'), 'utf8'))
    expect(record.origin).toBe('https://dms-staging-tb9w.onrender.com')
    expect(record.status).toBe('passed')
    expect(record.drives[0].steps[0].screenshot).toBe('01 Tag/01 Er meldet sich an.png')
    // A second run starts from an empty folder: nothing of the first is left.
    const second = new StepShots({ folder: './steps' })
    second.onBegin({ configFile, projects: [{ use: {} }] } as never)
    second.onEnd({ status: 'passed' })
    expect(existsSync(join(folder, '01 Tag'))).toBe(false)
    expect(JSON.parse(readFileSync(join(folder, 'steps.json'), 'utf8')).drives).toEqual([])
    expect(readFileSync(join(root, 'keep.txt'), 'utf8')).toBe('outside')
  })
})
