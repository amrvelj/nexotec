import { expect, type Page } from '@playwright/test'
import { test } from './fixtures'
import { openPendingContract } from './pendingContract'

// KAN-1718: react-number-format turns a comma into the point only where one character is typed; in a
// pasted text it dropped it, so «0,5» became 5 and «12,500» became 12'500. Here with the browser's own
// clipboard and its own drag, because jsdom has neither.

test.use({ permissions: ['clipboard-read', 'clipboard-write'] })

const deposit = (page: Page) => page.getByTestId('deal-deposit').getByRole('textbox', { name: /^Anzahlung/ })

const copy = (page: Page, text: string) => page.evaluate((copied) => navigator.clipboard.writeText(copied), text)

/** Over the whole amount. Focused by script, the field rewrites its text and sets a caret in a timer after it:
 * a «select all» in between, which no hand is quick enough for, is lost. So it is selected until it holds. */
async function paste(page: Page, text: string) {
  await copy(page, text)
  await deposit(page).focus()
  await expect(async () => {
    await page.keyboard.press('ControlOrMeta+a')
    await page.waitForTimeout(50)
    const unselected = await deposit(page).evaluate((el: HTMLInputElement) => el.value.length - (el.selectionEnd! - el.selectionStart!))
    expect(unselected).toBe(0)
  }).toPass()
  await page.keyboard.press('ControlOrMeta+v')
}

for (const [text, shown, amount] of [
  ['0,5', 'CHF 0.5', '0.5'],
  ['1.234,50', "CHF 1'234.5", '1234.5'],
  ["CHF 12’500.–\r\n", "CHF 12'500", '12500'],
] as const) {
  test(`a pasted «${text.trim()}» is read, shown and saved as ${amount}`, async ({ page }) => {
    const saved = await openPendingContract(page, '6500.00')
    await expect(deposit(page)).toHaveValue("CHF 6'500.00")
    await paste(page, text)
    await expect(deposit(page)).toHaveValue(shown)
    await expect.poll(() => saved).toEqual([{ depositAmount: amount }])
  })
}

test('two cells copied from a list are two figures, never one', async ({ page }) => {
  const saved = await openPendingContract(page, '6500.00')
  // The browser would write the line break as nothing, and 100200 would be saved.
  await paste(page, '100\r\n200')
  await expect(page.getByTestId('deal-deposit').getByRole('alert')).toBeVisible()
  await expect(deposit(page)).toHaveValue("CHF 6'500")
  expect(saved).toEqual([])
})

test('a pasted «12,500» is refused in words: the amount stays, nothing is saved', async ({ page }) => {
  const saved = await openPendingContract(page, '6500.00')
  await paste(page, '12,500')
  await expect(page.getByTestId('deal-deposit').getByRole('alert')).toContainText('«12,500»')
  await expect(deposit(page)).toHaveValue("CHF 6'500")
  // Longer than the field waits before it saves by itself.
  await page.waitForTimeout(1_000)
  expect(saved).toEqual([])
  // What is typed next is taken, and the sentence goes.
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.type('12500')
  await expect(page.getByTestId('deal-deposit').getByRole('alert')).toHaveCount(0)
  await expect.poll(() => saved).toEqual([{ depositAmount: '12500' }])
})

test('a pasted «12,500» behind the amount is refused as well, never read as one figure with it', async ({ page }) => {
  const saved = await openPendingContract(page, '6500.00')
  await copy(page, '12,500')
  await deposit(page).focus()
  await page.waitForTimeout(50)
  await page.keyboard.press('End')
  await page.keyboard.press('ControlOrMeta+v')
  // Before, this read CHF 650'012.50.
  await expect(page.getByTestId('deal-deposit').getByRole('alert')).toContainText('«12,500»')
  await expect(deposit(page)).toHaveValue("CHF 6'500")
  expect(saved).toEqual([])
})

test('an amount dragged into the field is read as a pasted one', async ({ page }) => {
  const saved = await openPendingContract(page, '6500.00')
  await deposit(page).fill('')
  await expect.poll(() => saved).toEqual([{ depositAmount: null }])
  await page.evaluate(() => {
    const note = document.createElement('p')
    note.id = 'mail'
    note.textContent = '1.234,50'
    note.style.cssText = 'position:fixed;top:4px;left:4px;z-index:9999;background:white'
    document.body.append(note)
    getSelection()!.selectAllChildren(note)
  })
  await deposit(page).scrollIntoViewIfNeeded()
  const from = (await page.locator('#mail').boundingBox())!
  const to = (await deposit(page).boundingBox())!
  await page.mouse.move(from.x + 10, from.y + from.height / 2)
  await page.mouse.down()
  await page.mouse.move(to.x + 20, to.y + to.height / 2, { steps: 10 })
  await page.mouse.up()
  await expect(deposit(page)).toHaveValue(/^CHF 1'234\.5/)
  await expect.poll(() => saved).toEqual([{ depositAmount: null }, { depositAmount: '1234.5' }])
})
