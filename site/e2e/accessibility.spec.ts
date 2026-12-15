import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { standInForAi, standInForScorecard, standInForTiles } from './stubs.ts'

// Every page, checked by axe against WCAG 2.2 A and AA. Anything it finds fails the build.
const PAGES = {
  home: '/',
  estimate: '/?home=1',
  ask: '/ask',
  listing: '/listing',
  accuracy: '/scorecard',
}

for (const [name, path] of Object.entries(PAGES)) {
  test(`the ${name} page passes axe's WCAG 2.2 AA checks`, async ({ page }) => {
    await standInForAi(page)
    await standInForTiles(page)
    await standInForScorecard(page)
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    const found = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
      .analyze()
    expect(found.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([])
  })
}
