import { expect, test, type Page } from '@playwright/test'
import { ANSWER, standInForAi, standInForTiles } from './stubs.ts'

const search = (page: Page) => page.getByRole('combobox', { name: 'Postcode or address' })
const homeTitle = (page: Page) => page.locator('#home-title')

/** The middle of one of the price map's dots, which are too small and close to aim at directly. */
async function dotAt(page: Page, n = 2000) {
  const dot = page.locator('.district-map svg circle').nth(n)
  await dot.scrollIntoViewIfNeeded()
  const box = (await dot.boundingBox())!
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

test('@smoke a postcode search leads to an estimate', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'What would it sell for?' })).toBeVisible()
  await search(page).fill('DL14 0JA')
  const first = page.getByRole('option').first()
  await expect(first).toContainText('DL14 0JA')
  await first.click()

  await expect(homeTitle(page)).toContainText('DL14 0JA')
  await expect(page).toHaveURL(/[?&]home=\d+/)
  const estimate = page.locator('section.estimate')
  await expect(estimate).toContainText(/£\d{2,3},\d{3}/)
  await expect(page.getByRole('heading', { name: 'Why this price?' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Similar homes sold nearby' })).toBeVisible()
})

test('an estimate shows the street map, similar sales and checks an asking price', async ({ page }) => {
  await standInForTiles(page)
  await page.goto('/')
  await search(page).fill('SE15 3AX')
  await page.getByRole('option').first().click()
  await expect(homeTitle(page)).toContainText('SE15 3AX')

  // Leaflet loads only now, and draws this home and its similar sales.
  const map = page.getByRole('region', { name: 'Map of this home and similar sales nearby' })
  await expect(map.locator('.leaflet-tile-loaded').first()).toBeAttached()
  await expect(map.locator('path.leaflet-interactive').first()).toBeAttached()
  await expect(
    page.getByRole('region', { name: 'Similar homes sold nearby' }).locator('tbody tr').first(),
  ).toBeVisible()

  await page.getByRole('textbox', { name: 'Asking price' }).fill('1000000')
  await expect(page.locator('section.card [role="status"]').filter({ hasText: /\S/ })).toContainText(/above|over|more/i)
})

test('an example postcode fills the search with its homes', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: /^SE15 3AX/ }).click()
  await expect(search(page)).toHaveValue('SE15 3AX')
  const options = page.getByRole('option')
  await expect(options.first()).toBeVisible()
  for (const text of await options.allTextContents()) expect(text).toContain('SE15 3AX')
})

test('the keyboard alone finds a home', async ({ page, isMobile }) => {
  test.skip(isMobile, 'a phone has no keyboard to tab with')
  await page.goto('/')
  await search(page).focus()
  await page.keyboard.type('DL14 0JA')
  await expect(page.getByRole('option').first()).toBeVisible()
  await page.keyboard.press('ArrowDown')
  await expect(search(page)).toHaveAttribute('aria-activedescendant', /.+/)
  await page.keyboard.press('Enter')
  await expect(homeTitle(page)).toContainText('DL14 0JA')
})

test('pointing at the price map names an area, and clicking searches it', async ({ page, isMobile }) => {
  test.skip(isMobile, 'tapping is tested below')
  await page.goto('/')
  const tip = page.locator('.map-tip')
  await expect(tip).toHaveText('Point at or tap an area to see its prices')
  const { x, y } = await dotAt(page)
  await page.mouse.move(x, y)
  await expect(tip).toContainText(/median £[\d,]+ · [\d,]+ sales/)
  const area = await tip.locator('strong').textContent()

  await page.mouse.click(x, y)
  await expect(search(page)).toHaveValue(area!)
})

test('on a phone the first tap names an area and the second searches it', async ({ page, isMobile }) => {
  test.skip(!isMobile, 'for touch screens')
  await page.goto('/')
  const { x, y } = await dotAt(page)
  await page.touchscreen.tap(x, y)
  await expect(page.locator('.map-tip')).toContainText(/median £/)
  await expect(search(page)).toHaveValue('')
  const area = await page.locator('.map-tip strong').textContent()
  await page.touchscreen.tap(x, y)
  await expect(search(page)).toHaveValue(area!)
})

test("a home that isn't there says so", async ({ page }) => {
  await page.goto('/?home=999999')
  await expect(page.getByRole('alert')).toHaveText("We don't have that home. Try searching again.")
})

test('Ask the data shows a saved example until the visitor asks', async ({ page }) => {
  const sent = await standInForAi(page)
  await page.goto('/ask')
  await expect(page.getByText(/^An example: a saved answer/)).toBeVisible()
  await expect(page.getByText('17 of 20 questions and listing reads left today')).toBeVisible()

  await page.getByLabel('Your question').fill('How many semis sold in DL14?')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(page.getByText(ANSWER.answer)).toBeVisible()
  await expect(page.getByText(/^An example: a saved answer/)).toHaveCount(0)
  expect(sent).toEqual([{ question: 'How many semis sold in DL14?' }])

  await page.getByText('How this was worked out (1 query)').click()
  await expect(page.getByText(ANSWER.queries[0].sql)).toBeVisible()
})

test('Read a listing shows the details and warning signs', async ({ page }) => {
  await standInForAi(page)
  await page.goto('/listing')
  const button = page.getByRole('button', { name: 'Read it' })
  await page.getByLabel("The listing's text").fill('Two bedroom terrace.')
  await expect(button).toBeDisabled()
  await page
    .getByLabel("The listing's text")
    .fill('A two bedroom terraced house, leasehold with 62 years remaining on the lease. Offers over £95,000.')
  await button.click()
  await expect(page.getByRole('heading', { name: 'What the listing says' })).toBeVisible()
  await expect(page.getByText('Short lease', { exact: true })).toBeVisible()
  await expect(page.getByRole('listitem').filter({ hasText: 'Short lease' })).toContainText(
    '62 years remaining on the lease',
  )
})

test('the home page uses no AI until asked', async ({ page }) => {
  const sent = await standInForAi(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'See it in action' })).toBeVisible()
  expect(sent).toEqual([])
})

for (const path of ['/', '/?home=1', '/ask', '/listing', '/scorecard']) {
  test(`${path} fits a phone's width`, async ({ page, isMobile }) => {
    test.skip(!isMobile, 'for phones')
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    const [wide, screen] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth])
    expect(wide).toBeLessThanOrEqual(screen)
  })
}
