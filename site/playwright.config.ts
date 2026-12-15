import { defineConfig, devices } from '@playwright/test'

// Browser tests of the whole site: the built pages, the C# API and a small real database
// (e2e/serve.mjs). With BASE_URL set, only the @smoke tests run, against that site: CI runs
// them on the live site after each deploy. They read only, and use no AI.
const live = process.env.BASE_URL
const ci = !!process.env.CI

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: ci,
  retries: ci ? 1 : 0,
  grep: live ? /@smoke/ : undefined,
  reporter: ci ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: live ?? 'http://localhost:5299',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // Playwright's own Chromium (npx playwright install chromium), unless PW_CHANNEL names an
    // installed browser (msedge, chrome) or PW_CHROMIUM gives the path of a Chromium.
    channel: process.env.PW_CHANNEL,
    launchOptions: process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : undefined,
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'phone', use: { ...devices['Pixel 7'] } },
  ],
  webServer: live
    ? undefined
    : {
        command: 'node e2e/serve.mjs',
        url: 'http://localhost:5299/api/about',
        timeout: 180_000,
        reuseExistingServer: !ci,
      },
})
