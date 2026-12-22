/**
 * A press sinks a row 1px, and nothing around the row may change (issue 1409). The sink and its
 * invisible click area once made a scroll bar appear in the table, and the page jumped 15px.
 * Playwright hides scroll bars in a headless browser, so this file shows them.
 */
import { BASE, expect, login, test } from './helpers'

test.use({ launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'] } })

for (const path of ['/overview', '/findings', '/images']) {
  test(`a press of a row on ${path} changes no size around the row`, async ({ page }) => {
    await login(page)
    for (const which of ['first', 'last'] as const) {
      await page.goto(`${BASE}${path}`)
      const row = page.locator('table:has(tr.press)').first().locator('tr.press')[which]()
      await expect(row).toBeVisible({ timeout: 20_000 })
      await page.waitForLoadState('networkidle')
      await row.scrollIntoViewIfNeeded()
      const sizes = () =>
        row.evaluate((e) => {
          const out: number[] = [document.documentElement.scrollHeight]
          for (let x = e.parentElement; x; x = x.parentElement) out.push(x.clientWidth, x.clientHeight, x.offsetHeight)
          return out
        })
      const top = () => row.evaluate((e) => e.getBoundingClientRect().top)
      await row.hover({ position: { x: 6, y: 8 } }) // left of the text of the first cell
      const [size, y] = [await sizes(), await top()]
      await page.mouse.down()
      await expect.poll(top).toBeCloseTo(y + 1, 1)
      expect(await sizes(), `${which} row`).toEqual(size)
      await page.mouse.up()
    }
  })
}
