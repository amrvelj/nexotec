import { expect } from '@playwright/test'
import { aBreak, aDay, correction, dayOff, NO_MAY, personDays, presence } from '../src/modules/worktime/test/dayFixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1876 (Z.04): the week of «Meine Zeit» is read at a glance. In the smallest window the desk supports no column
// lies beyond its edge, in any language, with the longest notes a day can have; and the day a notification leads to is in sight.

const DAYS = [
  aDay('2027-01-04', { actualMinutes: 501, differenceMinutes: 11, presences: [presence('2027-01-04', '07:26', '12:01'), presence('2027-01-04', '12:58', '17:04')], breaks: [aBreak({ may: { mark: true } }), aBreak({ breakId: 'b-2', name: 'Kaffeepause Werkstatt', startsAt: '15:00:00', endsAt: '15:15:00', minutes: 15, countsAsWorkingTime: true })] }),
  aDay('2027-01-05', { presences: [presence('2027-01-05', '07:29', '12:00'), presence('2027-01-05', '13:00', '17:32')], shortBreak: { requiredMinutes: 60, restMinutes: 0 }, breaks: [aBreak({ taken: false, may: { mark: true }, mark: { byName: 'Urs Brunner', at: '2027-01-06T08:00:00Z' } })], may: { add: true, addNeedsReason: true } }),
  aDay('2027-01-06', { presences: [presence('2027-01-06', '07:24', '12:03'), presence('2027-01-06', '22:00', '02:00', { endedAt: '2027-01-07T01:00:00Z' })] }),
  aDay('2027-01-07', {
    actualMinutes: 487,
    differenceMinutes: -3,
    presences: [
      presence('2027-01-07', '07:10', '12:00', {
        corrections: [correction({ oldStartedAt: '2027-01-07T06:31:00Z', oldEndedAt: '2027-01-07T11:00:00Z', newStartedAt: '2027-01-07T06:10:00Z', newEndedAt: '2027-01-07T11:00:00Z', byName: 'Urs Brunner', reason: 'Panne auf der A1' })],
      }),
    ],
  }),
  aDay('2027-01-08', { actualMinutes: 0, differenceMinutes: -490, presences: [presence('2027-01-08', '12:59', null, { endMissing: true, may: { ...NO_MAY, complete: true } })] }),
  dayOff('2027-01-09'),
  dayOff('2027-01-10'),
]
const TODAY = aDay('2027-01-11', { actualMinutes: 206, differenceMinutes: -284, presences: [presence('2027-01-11', '07:28', null, { may: { ...NO_MAY, correct: true } })], may: { add: true, addNeedsReason: false }, breaks: [aBreak({ may: { mark: true } }), aBreak({ breakId: 'b-2', name: 'Mittag', startsAt: '12:00:00', endsAt: '13:00:00', minutes: 0 })] })
const TOTAL = { targetMinutes: 2450, actualMinutes: 2532, differenceMinutes: 82, throughDay: '2027-01-10' }

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  // KAN-1878: below 1440 px the notes stand below their day, from there on in their column (Z.04).
  for (const width of [1280, 1440]) test(`the week shows every column at ${width} px in ${language}`, async ({ page }) => {
    await page.clock.setFixedTime(new Date('2027-01-11T10:14:00Z'))
    await page.setViewportSize({ width, height: 800 })
    await serveStaffSession(page, { writableCapabilities: ['own_time'], stamp: { stamps: true, open: { id: 'p', startedAt: '2027-01-11T06:28:00Z' } } })
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.route('**/worktime/people/*/days?*', (route) =>
      route.fulfill({ json: route.request().url().includes('from=2027-01-11') ? personDays([TODAY]) : personDays(DAYS, TOTAL) }),
    )
    await page.goto('/time?day=2027-01-08')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    const opened = page.locator('tr[aria-current="date"]')
    await expect(opened).toBeInViewport()
    const seen = await page.locator('table').first().evaluate((table) => {
      const window_ = table.closest('[data-overlayscrollbars-viewport], .mantine-ScrollArea-viewport') ?? table.parentElement!
      const edge = window_.getBoundingClientRect().right
      return {
        beyond: [...table.querySelectorAll('th, td')].filter((cell) => cell.getBoundingClientRect().right > edge + 1).length,
        notes: Math.min(...[...table.querySelectorAll('[data-notes]')].map((cell) => cell.getBoundingClientRect().width)),
        columns: table.querySelectorAll('thead th').length,
        broken: [...table.querySelectorAll('td[data-times] span > span')].filter((times) => times.getBoundingClientRect().height > 30).length,
        timed: table.querySelectorAll('td[data-times] span > span').length,
        cut: [...table.querySelectorAll('td')].filter((cell) => cell.scrollWidth > cell.clientWidth + 1).map((cell) => cell.textContent),
      }
    })
    expect(seen).toMatchObject({ columns: width < 1440 ? 8 : 9, beyond: 0, cut: [], broken: 0, timed: 8 })
    // A correction is a sentence, not a column of single words.
    expect(seen.notes).toBeGreaterThan(200)
    // The names below the line of today are whole and lie beside each other and the times.
    const below = await page.locator('[data-today="name"]').evaluateAll((names) => names.map((name) => ({ cut: name.scrollWidth > name.clientWidth, left: name.getBoundingClientRect().left, right: name.getBoundingClientRect().right })))
    expect(below.map((name) => name.cut)).toEqual([false, false])
    expect(below[0].right).toBeLessThanOrEqual(below[1].left + 0.5)
    // Its line of today: the sentences on both sides leave it room.
    expect((await page.locator('[data-today="hours"]').first().locator('..').boundingBox())!.width).toBeGreaterThan(200)
  })
}
