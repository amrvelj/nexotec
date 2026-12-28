import { expect, type Page } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'
import { openPendingContract } from './pendingContract'

// KAN-1376: a CHF field drops its two fixed decimals while it has the focus. Reached with Tab, the
// browser had selected the figure, and the rewrite lost that selection: the typed figure was appended
// to the old one («7000» over 6500 became 65'007'000) and the page saved it by itself. Here with the
// real keyboard, because jsdom sets a selection at another moment than a browser does.

const deposit = (page: Page) => page.getByTestId('deal-deposit').getByRole('textbox', { name: /^Anzahlung/ })
const selection = (page: Page) =>
  deposit(page).evaluate((el: HTMLInputElement) => ({ start: el.selectionStart, end: el.selectionEnd, length: el.value.length }))

/** Into the deposit with Tab, from the hint icon before it. */
async function tabInto(page: Page) {
  await page.getByTestId('deal-deposit').locator('[data-field-hint]').first().focus()
  await page.keyboard.press('Tab')
  await expect(deposit(page)).toBeFocused()
}

for (const [kind, held, shown] of [
  ['a whole amount', '6500.00', "CHF 6'500.00"],
  ['an amount ending in 0', '8250.50', "CHF 8'250.50"],
  ['an amount with Rappen', '6500.55', "CHF 6'500.55"],
] as const) {
  test(`Tab into ${kind} and type: the new figure replaces it, on screen and in what is saved`, async ({ page }) => {
    const saved = await openPendingContract(page, held)
    await expect(deposit(page)).toHaveValue(shown)
    await tabInto(page)
    await page.keyboard.type('7000')
    await expect(deposit(page)).toHaveValue("CHF 7'000")
    await expect.poll(() => saved).toEqual([{ depositAmount: '7000' }])
  })
}

// A switch to another tab or window fires `blur` on the field, though it stays the document's active
// element. A page driven here always counts as focused, so the browser's events are given to it.
test('a switch to another window and back keeps the figure selected: the new one replaces it', async ({ page }) => {
  const saved = await openPendingContract(page, '6500.00')
  await tabInto(page)
  const given = (own: string, bubbling: string) =>
    deposit(page).evaluate((field, names) => {
      field.dispatchEvent(new FocusEvent(names.own))
      field.dispatchEvent(new FocusEvent(names.bubbling, { bubbles: true }))
    }, { own, bubbling })
  await given('blur', 'focusout')
  await page.waitForTimeout(50)
  await given('focus', 'focusin')
  await page.waitForTimeout(50)
  const { start, end, length } = await selection(page)
  expect([start, end]).toEqual([0, length])
  await page.keyboard.type('7000')
  await expect(deposit(page)).toHaveValue("CHF 7'000")
  await expect.poll(() => saved).toEqual([{ depositAmount: '7000' }])
  // Left for another field, it shows its two decimals again.
  await page.keyboard.press('Tab')
  await expect(deposit(page)).toHaveValue("CHF 7'000.00")
})

test('Shift+Tab selects the figure as well', async ({ page }) => {
  await openPendingContract(page, '6500.00')
  await tabInto(page)
  await page.keyboard.press('Tab')
  await page.keyboard.press('Shift+Tab')
  await expect(deposit(page)).toBeFocused()
  const { start, end, length } = await selection(page)
  expect([start, end]).toEqual([0, length])
})

for (const held of ['6500.00', '6500.55']) {
  test(`a mouse click into ${held} keeps its caret where it was pressed, also after Tab went through the field`, async ({ page }) => {
    await openPendingContract(page, held)
    await tabInto(page)
    await page.keyboard.press('Tab')
    // Right behind «CHF 6», well before the end of the figure.
    const box = (await deposit(page).boundingBox())!
    const x = await deposit(page).evaluate((el: HTMLInputElement) => {
      const style = getComputedStyle(el)
      const canvas = document.createElement('canvas').getContext('2d')!
      canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`
      return parseFloat(style.paddingLeft) + canvas.measureText('CHF 6').width
    })
    await page.mouse.click(box.x + x, box.y + box.height / 2)
    await expect(deposit(page)).toBeFocused()
    // react-number-format may correct the caret in a timer of its own.
    await page.waitForTimeout(50)
    const { start, end } = await selection(page)
    expect([start, end]).toEqual([5, 5])
  })
}

// A refused figure ends the blur in the field (KAN-1714), and the fixed decimals must come back all the same.
test('Tab leaves an amount outside its bounds: it is refused in words, and the focus goes on', async ({ page }) => {
  await serveStaffSession(page, { writableCapabilities: ['contacts', 'contact_customer_role'] })
  await page.goto('/contacts/new')
  await page.getByRole('button', { name: 'Weitere Angaben' }).click()
  const limit = page.getByRole('textbox', { name: 'Kreditlimite (Richtwert)' })
  await limit.focus()
  await page.keyboard.type('-5')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('textbox', { name: 'IBAN' })).toBeFocused()
  await expect(limit).toHaveAttribute('aria-invalid', 'true')
  await expect(page.getByRole('alert').filter({ hasText: 'Darf nicht tiefer als CHF 0.00 sein' })).toBeVisible()
  await expect(limit).toHaveValue('-CHF 5.00')
})
