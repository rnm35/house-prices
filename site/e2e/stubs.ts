// Stand-ins, in the browser, for what the test site doesn't have: the AI (which costs money
// and needs a key), the map tiles (which need an Ordnance Survey key) and the scorecard
// (filled monthly by a job). Everything else comes from the real API and database.
import type { Page } from '@playwright/test'
import type { AiStatus, AskAnswer, ListingReading, MapInfo, Scorecard } from '../src/api.ts'

export const ANSWER: AskAnswer = {
  answer: '12 semi-detached homes sold in DL14 in the last year, for a median of £118,000.',
  queries: [
    {
      sql: "select count(*) as sales from sales where outward = 'DL14' and type = 'S'",
      columns: ['sales'],
      rows: [[12]],
      more: false,
      problem: null,
    },
  ],
  answered: true,
}

export const READING: ListingReading = {
  details: {
    address: '12 Example Road',
    postcode: 'DL14 0JA',
    type: 'terraced',
    tenure: 'leasehold',
    bedrooms: 2,
    askingPrice: 95000,
    floorAreaSqm: null,
    leaseYearsLeft: 62,
  },
  flags: [{ flag: 'short_lease', quote: '62 years remaining on the lease' }],
  home: null,
}

const STATUS: AiStatus = { ask: true, listing: true, model: 'test', dailyLimit: 20, leftToday: 17 }

/** The AI pages' calls, answered with ANSWER and READING. Returns the questions sent. */
export async function standInForAi(page: Page) {
  const sent: unknown[] = []
  await page.route('**/api/ai', (r) => r.fulfill({ json: STATUS }))
  await page.route('**/api/ask', async (r) => {
    sent.push(r.request().postDataJSON())
    await r.fulfill({ json: ANSWER })
  })
  await page.route('**/api/listing', async (r) => {
    sent.push(r.request().postDataJSON())
    await r.fulfill({ json: READING })
  })
  return sent
}

// A transparent 1x1 PNG.
const TILE = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
  'base64',
)

/** A street map with blank tiles, so the map and its markers are drawn. */
export async function standInForTiles(page: Page) {
  const map: MapInfo = {
    available: true,
    tiles: '/api/tiles/{z}/{x}/{y}.png',
    minZoom: 7,
    maxZoom: 16,
    attribution: 'Test tiles',
  }
  await page.route('**/api/map', (r) => r.fulfill({ json: map }))
  await page.route('**/api/tiles/**', (r) => r.fulfill({ body: TILE, contentType: 'image/png' }))
}

/** One scored month, shaped like the live one. */
export async function standInForScorecard(page: Page) {
  const scores = [
    ['All', 36050, 0.078, 0.61, 0.86, 0.792, 0.37],
    ['Flats', 3120, 0.121, 0.44, 0.72, 0.741, 0.48],
  ] as const
  const scorecard: Scorecard = {
    models: [{ fingerprint: 'cd3c57c94e4123bf', asOf: '2026-08-15', firstSeen: '2026-12-14T22:57:00Z' }],
    releases: [
      {
        released: '2026-11-27',
        fingerprint: 'cd3c57c94e4123bf',
        asOf: '2026-08-15',
        rows: 98000,
        additions: 91000,
        counted: 40000,
        scored: 36050,
        scoredAt: '2026-12-15T10:00:00Z',
        scores: scores.map(([group, sales, typicalMiss, within10, within20, rangeRight, rangeWidth]) => ({
          group,
          sales,
          typicalMiss,
          within10,
          within20,
          rangeRight,
          rangeWidth,
        })),
      },
    ],
  }
  await page.route('**/api/scorecard', (r) => r.fulfill({ json: scorecard }))
}
