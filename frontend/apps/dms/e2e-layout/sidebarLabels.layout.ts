import { expect } from '@playwright/test'
import { serveStaffSession, test } from './fixtures'

// KAN-946 (§ i18n: no ellipsis on a label): at 1440 px the sidebar cut
// «Kontowiederherstell…» in German and four entries in French («Ressources du
// planning», «Récupération de compte», «Intégrer une entreprise»,
// «Utilisateurs de la plateforme»). Every entry of the expanded sidebar, both
// collapsible groups open, shows its whole label in each UI language: a long
// one wraps onto a second line, never a cut.

for (const language of ['de', 'fr', 'it', 'en'] as const) {
  test(`every sidebar label is whole in ${language}`, async ({ page }) => {
    await serveStaffSession(page)
    // Registered after the session's: answers first.
    await page.route('**/v1/me/preferences/ui', (route) => route.fulfill({ json: { payload: { uiLanguage: language } } }))
    await page.goto('/administration/business/users')
    await expect(page.locator('html')).toHaveAttribute('lang', new RegExp(`^${language}`))
    const nexotec = page.locator('[data-nav-group-heading="nexotec"] button[aria-expanded]')
    if ((await nexotec.getAttribute('aria-expanded')) === 'false') await nexotec.click()
    await expect(nexotec).toHaveAttribute('aria-expanded', 'true')

    const cut = await page.locator('[data-sidebar-scroll] [data-nav-label]').evaluateAll((labels) =>
      labels
        .filter((el) => (el as HTMLElement).offsetParent !== null)
        .filter((el) => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)
        .map((el) => el.textContent),
    )
    expect(await page.locator('[data-sidebar-scroll] [data-nav-label]').count()).toBeGreaterThan(10)
    expect(cut, `labels cut in ${language}`).toEqual([])
  })
}
