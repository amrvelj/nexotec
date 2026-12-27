import { readFileSync } from 'node:fs'
import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-1290 (Anto, 25.12.2026): the kit wizard's step line ran past its card on a narrow window: on
// «Betrieb aufnehmen» at 420 px the third step was cut and the last two were outside. When the
// names do not fit on one line, the line now holds the circles alone and the current step's full
// name stands under them; when they fit, it is as it was. Only a browser knows the widths, and they
// differ by language, so this runs in all four.

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
type Language = (typeof LANGUAGES)[number]

interface OnboardingTexts {
  steps: Record<'group' | 'legal' | 'modules' | 'manager' | 'review', string>
  actions: { next: string }
}

function onboardingTexts(language: Language): OnboardingTexts {
  return JSON.parse(readFileSync(new URL(`../src/i18n/locales/${language}/onboarding.json`, import.meta.url), 'utf8')) as OnboardingTexts
}

function stepNames(language: Language): string[] {
  const { group, legal, modules, manager, review } = onboardingTexts(language).steps
  return [group, legal, modules, manager, review]
}

async function openOnboarding(page: Page, language: Language): Promise<void> {
  await serveStaffSession(page)
  // Registered after the session's: answers first.
  await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
  await page.goto('/platform/dealerships/onboarding')
  await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
  await expect(page.locator('[data-process-bar]')).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
}

/** Fills the open step's required fields, whatever their language: a list takes its first value. */
async function fillStep(page: Page): Promise<void> {
  for (const field of await page.locator('main input[required]').all()) {
    if ((await field.getAttribute('aria-haspopup')) === 'listbox') {
      await field.click()
      await page.getByRole('option').first().click()
    } else {
      await field.fill('1')
    }
  }
}

/** Where the step line's parts are, against the line's own box and its card's. */
async function drawing(page: Page) {
  return page.evaluate(() => {
    const line = document.querySelector('[data-step-line]') as HTMLElement
    const card = line.closest('.mantine-Paper-root') as HTMLElement
    const box = (element: Element) => {
      const { left, right, top, bottom } = element.getBoundingClientRect()
      return { left, right, top, bottom }
    }
    const name = document.querySelector('[data-current-step-name]') as HTMLElement | null
    return {
      card: box(card),
      line: box(line),
      circles: [...line.querySelectorAll('[data-step-circle]')].map(box),
      names: [...line.querySelectorAll('[data-step-name]')].map(box),
      current: name && {
        ...box(name),
        text: name.textContent,
        weight: Number(getComputedStyle(name).fontWeight),
        cut: name.scrollWidth > name.clientWidth || name.scrollHeight > name.clientHeight + 1,
      },
    }
  })
}

for (const language of LANGUAGES) {
  test(`at 420 px every step is inside its card and the current one is named in full (${language})`, async ({ page }) => {
    await page.setViewportSize({ width: 420, height: 800 })
    await openOnboarding(page, language)
    const names = stepNames(language)

    // Up to the first manager, whose name is the longest («Premier responsable»).
    for (const step of [0, 1, 2, 3]) {
      const current = page.locator('[data-current-step-name]')
      await expect(current).toHaveText(names[step])
      const drawn = await drawing(page)
      expect(drawn.circles).toHaveLength(5)
      for (const [index, circle] of drawn.circles.entries()) {
        expect(circle.left, `circle ${index + 1} starts inside the card`).toBeGreaterThan(drawn.card.left)
        expect(circle.right, `circle ${index + 1} ends inside the card`).toBeLessThan(drawn.card.right)
        expect(circle.top, `circle ${index + 1} is on the one line`).toBeCloseTo(drawn.circles[0].top, 1)
        // Joined by a line: room for one stands between two circles.
        if (index > 0) expect(circle.left - drawn.circles[index - 1].right).toBeGreaterThan(12)
      }
      expect(drawn.current?.top, 'the name stands under the circles').toBeGreaterThanOrEqual(drawn.circles[0].bottom)
      expect(drawn.current?.left, 'left-aligned with the first circle').toBeCloseTo(drawn.circles[0].left, 1)
      expect(drawn.current?.right).toBeLessThan(drawn.card.right)
      expect(drawn.current?.cut, 'the name is never cut').toBe(false)
      expect(drawn.current?.weight).toBeGreaterThanOrEqual(600)

      // Finished steps show ✓, the current and later ones their number.
      await expect(page.locator('[data-step-circle] svg')).toHaveCount(step)
      await expect(page.locator('[data-step-circle]').nth(step)).toHaveText(String(step + 1))
      // For assistive technology: every step by its full name, the current one marked.
      await expect(page.locator('[data-step-line]')).toMatchAriaSnapshot(
        `- list:\n${names.map((name) => `  - listitem: ${name}`).join('\n')}`,
      )
      await expect(page.locator('[data-step-line] > [aria-current="step"]')).toHaveText(new RegExp(`${names[step]}$`))

      if (process.env.KAN1290_SCREENSHOT_DIR) {
        await page.screenshot({ path: `${process.env.KAN1290_SCREENSHOT_DIR}/kan1290-step-line-${language}-${step + 1}.png` })
      }
      if (step === 3) break
      await fillStep(page)
      await page.getByRole('button', { name: onboardingTexts(language).actions.next, exact: true }).click()
    }

    // A circle names its step on hover.
    await page.locator('[data-step-circle]').nth(4).hover()
    await expect(page.getByRole('tooltip')).toHaveText(names[4])
  })

  test(`the step line changes form exactly where the names stop fitting (${language})`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await openOnboarding(page, language)
    // The width the full form needs, read off its own drawing: each circle with its name, and the
    // margins of the joining lines, which shrink to nothing.
    const { needed, beside } = await page.evaluate(() => {
      const line = document.querySelector('[data-step-line]') as HTMLElement
      const card = line.closest('.mantine-Paper-root') as HTMLElement
      let sum = 0
      for (const step of line.children) {
        const [named, joining] = [...step.children]
        sum += named.getBoundingClientRect().width
        if (joining) sum += parseFloat(getComputedStyle(joining).marginLeft) + parseFloat(getComputedStyle(joining).marginRight)
      }
      return { needed: sum, beside: card.getBoundingClientRect().width - line.getBoundingClientRect().width }
    })
    // The card is made narrower, not the window: the form follows the room there is.
    const giveTheLine = (width: number) =>
      page.evaluate((cardWidth) => {
        const card = document.querySelector('[data-step-line]')!.closest('.mantine-Paper-root') as HTMLElement
        card.style.width = `${cardWidth}px`
      }, width + beside)
    const current = page.locator('[data-current-step-name]')

    for (const [width, fits] of [
      [Math.ceil(needed), true],
      [Math.floor(needed) - 1, false],
      [Math.ceil(needed), true],
    ] as const) {
      await giveTheLine(width)
      await expect(current).toHaveCount(fits ? 0 : 1)
      const drawn = await drawing(page)
      expect(drawn.line.right - drawn.line.left).toBeCloseTo(width, 1)
      if (!fits) continue
      for (const [index, name] of drawn.names.entries()) {
        expect(name.left, `${stepNames(language)[index]} stands beside its circle`).toBeCloseTo(drawn.circles[index].right + 8, 1)
        expect(name.right, `${stepNames(language)[index]} is inside the line`).toBeLessThanOrEqual(drawn.line.right + 0.1)
      }
    }
  })
}

// The last step of the same screen: everything typed can be read before the Betrieb is created.
for (const language of LANGUAGES) {
  test(`at 420 px the review's entries stand inside the card, whole (${language})`, async ({ page }) => {
    await page.setViewportSize({ width: 420, height: 800 })
    await openOnboarding(page, language)
    const { next } = onboardingTexts(language).actions
    for (const step of [0, 1, 2, 3]) {
      await fillStep(page)
      if (step === 1) await page.locator('main input[required]').first().fill('Prüfgarage Verwaltung Aktiengesellschaft')
      if (step === 3) {
        await page.locator('main input[type="email"]').fill('paul.pruefer@testgarage-verwaltung.staging.example')
        // The main role, a field of several values, carries no `required` of its own.
        await page.locator('main .mantine-MultiSelect-input').click()
        await page.getByRole('option').first().click()
        await page.keyboard.press('Escape')
      }
      await page.getByRole('button', { name: next, exact: true }).click()
    }
    await expect(page.getByRole('table')).toContainText('paul.pruefer@')
    const outside = await page.getByRole('table').evaluate((table) => {
      const card = table.closest('.mantine-Paper-root')!.getBoundingClientRect()
      return [...table.querySelectorAll('th, td')]
        .filter((cell) => {
          const text = document.createRange()
          text.selectNodeContents(cell)
          return cell.getBoundingClientRect().right > card.right || text.getBoundingClientRect().right > cell.getBoundingClientRect().right
        })
        .map((cell) => cell.textContent)
    })
    if (process.env.LANE_SHOTS) await page.screenshot({ path: `${process.env.LANE_SHOTS}/onboarding-${language}.png`, fullPage: true })
    expect(outside).toEqual([])
  })
}
