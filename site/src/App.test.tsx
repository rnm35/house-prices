import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { Address, HomeAnswer, Sale } from './api'
import App from './App'

const addresses: Address[] = [
  { id: 7, text: '92 TOFT HILL', postcode: 'DL14 0JA', type: 'D' },
  { id: 8, text: '94 TOFT HILL', postcode: 'DL14 0JA', type: 'S' },
]

const home = (id: number, soldBefore = true): HomeAnswer => ({
  id,
  address: '92 TOFT HILL',
  postcode: 'DL14 0JA',
  type: 'D',
  tenure: 'F',
  where: { lat: 54.62, lon: -1.68 },
  estimate: { low: 212_348.6, middle: 261_016.8, high: 335_908.6 },
  why: soldBefore
    ? {
        startingPoint: 'last sale',
        startingPrice: 251_162.8,
        lastPrice: 180_000,
        lastSold: '2017-06-23',
        localPriceChange: 0.3953,
        modelAdjustment: 0.0392,
      }
    : {
        startingPoint: 'local average',
        startingPrice: 251_162.8,
        lastPrice: null,
        lastSold: null,
        localPriceChange: null,
        modelAdjustment: 0.0392,
      },
})

const sales: Sale[] = [
  {
    price: 240_000,
    date: '2026-03-13',
    address: '1 CHAPEL MEWS',
    postcode: 'DL14 0LD',
    type: 'D',
    metres: 59,
    where: { lat: 54.6205, lon: -1.6805 },
  },
]

let asked: string[]

/** A pretend API: answers by path, and remembers what was asked. */
function fakeApi(answers: Record<string, unknown>) {
  asked = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path: string) => {
      asked.push(path)
      const key = Object.keys(answers).find((k) => path.startsWith(k))
      return key === undefined
        ? new Response('', { status: 404 })
        : new Response(JSON.stringify(answers[key]), { status: 200 })
    }),
  )
}

beforeEach(() => {
  window.history.replaceState(null, '', '/')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: ['COUNTY DURHAM'] },
    '/api/addresses': addresses,
    '/api/homes/7/similar-sales': sales,
    '/api/homes/7': home(7),
    '/api/homes/9/similar-sales': [],
    '/api/homes/9': home(9, false),
  })
})

afterEach(() => vi.unstubAllGlobals())

test('says where estimates cover and when they are from', async () => {
  render(<App />)
  expect(await screen.findByText('Estimates are of prices on 15 August 2026.')).toBeInTheDocument()
  expect(screen.getByText(/any home in County Durham/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'privacy' })).toHaveAttribute('href', '/privacy.html')
})

test('finds a home by keyboard and shows its estimate, reasons and similar sales', async () => {
  const user = userEvent.setup()
  render(<App />)
  const box = screen.getByRole('combobox', { name: 'Postcode or address' })
  await user.type(box, 'dl14 0ja')
  expect(await screen.findByRole('option', { name: /94 Toft Hill/ })).toBeInTheDocument()
  expect(asked).toContain('/api/addresses?q=dl14%200ja&limit=10')

  await user.keyboard('{ArrowDown}{Enter}')
  expect(await screen.findByRole('heading', { name: '92 Toft Hill, DL14 0JA' })).toBeInTheDocument()
  expect(window.location.search).toBe('?home=7')
  expect(document.title).toBe('92 Toft Hill, DL14 0JA · House prices')
  expect(box).toHaveValue('92 Toft Hill, DL14 0JA')
  // Showing the chosen address doesn't search again or reopen the list.
  await new Promise((r) => setTimeout(r, 400))
  expect(asked.filter((p) => p.startsWith('/api/addresses'))).toHaveLength(1)
  expect(screen.queryByRole('listbox')).not.toBeInTheDocument()

  const estimate = screen.getByRole('region', { name: 'Estimated price' })
  expect(within(estimate).getByText('£261,000')).toBeInTheDocument()
  expect(estimate).toHaveTextContent('Likely between £212,000 and £336,000')

  const why = screen.getByRole('region', { name: 'Why this price?' })
  expect(why).toHaveTextContent('Last sold in June 2017£180,000')
  expect(why).toHaveTextContent('Local prices since then: +40%£251,000')
  expect(why).toHaveTextContent('everything else it knows: +4%£261,000')

  const table = screen.getByRole('table')
  expect(table).toHaveTextContent('1 Chapel Mews, DL14 0LD£240,000March 202660 m')
})

test('short searches ask nothing of the API', async () => {
  const user = userEvent.setup()
  render(<App />)
  await user.type(screen.getByRole('combobox'), 'dl')
  await new Promise((r) => setTimeout(r, 400))
  expect(asked.some((p) => p.startsWith('/api/addresses'))).toBe(false)
  expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
})

test('a home never sold before starts from the local average', async () => {
  window.history.replaceState(null, '', '/?home=9')
  render(<App />)
  const why = await screen.findByRole('region', { name: 'Why this price?' })
  expect(why).toHaveTextContent('No earlier sale on record')
  expect(screen.getByText('No sales of this type of home nearby in the last two years.')).toBeInTheDocument()
})

test('checks an asking price as it is typed', async () => {
  window.history.replaceState(null, '', '/?home=7')
  const user = userEvent.setup()
  render(<App />)
  const asking = await screen.findByRole('textbox', { name: 'Asking price' })
  await user.type(asking, '£350k')
  expect(screen.getByText('Above the range.')).toBeInTheDocument()
  await user.clear(asking)
  await user.type(asking, 'lots')
  expect(screen.getByText('Enter a price such as 250000 or £250k.')).toBeInTheDocument()
})

test('with map tiles available, the home and similar sales are shown on a map', async () => {
  fakeApi({
    '/api/map': {
      available: true,
      tiles: '/api/tiles/{z}/{x}/{y}.png',
      minZoom: 7,
      maxZoom: 16,
      attribution: 'Contains OS data © Crown copyright and database right 2026',
    },
    '/api/homes/7/similar-sales': sales,
    '/api/homes/7': home(7),
  })
  window.history.replaceState(null, '', '/?home=7')
  render(<App />)
  const map = await screen.findByRole('region', { name: 'Map of this home and similar sales nearby' })
  expect(map).toHaveTextContent('Contains OS data © Crown copyright')
  expect(map.querySelectorAll('path.leaflet-interactive')).toHaveLength(2) // the home and one sale
  const tiles = [...map.querySelectorAll('img.leaflet-tile')].map((img) => img.getAttribute('src'))
  expect(tiles.length).toBeGreaterThan(0)
  expect(tiles.every((src) => /^\/api\/tiles\/1[0-6]\/\d+\/\d+\.png$/.test(src ?? ''))).toBe(true)
})

test('without map tiles there is no map', async () => {
  window.history.replaceState(null, '', '/?home=7')
  render(<App />)
  await screen.findByRole('region', { name: 'Why this price?' })
  expect(screen.queryByRole('heading', { name: 'On the map' })).not.toBeInTheDocument()
})

test('an unknown home says so', async () => {
  window.history.replaceState(null, '', '/?home=12345')
  render(<App />)
  expect(await screen.findByRole('alert')).toHaveTextContent("We don't have that home.")
})

const scored = (released: string, miss: number) => ({
  released,
  fingerprint: 'cd3c57c94e4123bf',
  asOf: '2026-08-15',
  rows: 95_542,
  additions: 90_316,
  counted: 40_832,
  scored: 36_050,
  scoredAt: `${released}T09:00:00Z`,
  scores: [
    {
      group: 'all homes',
      sales: 36_050,
      typicalMiss: miss,
      within10: 0.62,
      within20: 0.89,
      rangeRight: 0.792,
      rangeWidth: 0.33,
    },
    {
      group: 'flat',
      sales: 5552,
      typicalMiss: 0.087,
      within10: 0.6,
      within20: 0.85,
      rangeRight: 0.779,
      rangeWidth: 0.34,
    },
    {
      group: 'estimate under 150k',
      sales: 3728,
      typicalMiss: 0.104,
      within10: 0.5,
      within20: 0.8,
      rangeRight: 0.777,
      rangeWidth: 0.42,
    },
    {
      group: 'sold 2026-09',
      sales: 18_395,
      typicalMiss: 0.077,
      within10: 0.6,
      within20: 0.9,
      rangeRight: 0.798,
      rangeWidth: 0.33,
    },
    {
      group: 'county: GREATER LONDON',
      sales: 3262,
      typicalMiss: 0.082,
      within10: 0.6,
      within20: 0.9,
      rangeRight: 0.786,
      rangeWidth: 0.33,
    },
  ],
})

const models = [{ fingerprint: 'cd3c57c94e4123bf', asOf: '2026-08-15', firstSeen: '2026-12-15T09:00:00Z' }]

test('the scorecard shows the latest file, month by month and where it does worse', async () => {
  window.history.replaceState(null, '', '/scorecard')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: 'all', model: 'cd3c57c94e4123bf' },
    '/api/scorecard': { models, releases: [scored('2027-01-29', 0.081), scored('2026-12-30', 0.078)] },
  })
  render(<App />)
  const latest = await screen.findByRole('region', { name: 'Latest: the file published 29 January 2027' })
  expect(latest).toHaveTextContent('Typical miss8.1%')
  expect(latest).toHaveTextContent('Sold within the range79.2%')
  expect(latest).toHaveTextContent('the site already knew 88.3% of those homes')
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument()

  const [overTime, breakdown] = screen.getAllByRole('table')
  expect(overTime).toHaveTextContent('30 December 202636,0507.8%79.2%cd3c57c9')
  expect(breakdown).toHaveTextContent('Flat5,5528.7%77.9%')
  expect(breakdown).toHaveTextContent('Estimated under £150k')
  expect(breakdown).toHaveTextContent('Sold in September 2026')
  expect(breakdown).toHaveTextContent('Greater London3,2628.2%78.6%')
})

test('before any file is scored, the scorecard says so and names the model', async () => {
  window.history.replaceState(null, '', '/scorecard')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: 'all', model: null },
    '/api/scorecard': { models, releases: [] },
  })
  render(<App />)
  expect(await screen.findByText(/No monthly file has been scored yet/)).toBeInTheDocument()
  expect(screen.getByText(/recorded on 15 December 2026/)).toHaveTextContent('cd3c57c94e4123bf')
})

test('the footer links to the scorecard', async () => {
  render(<App />)
  expect(await screen.findByRole('link', { name: 'How accurate it has been' })).toHaveAttribute('href', '/scorecard')
})

const aiOn = { ask: true, listing: true, model: 'claude-haiku-5-5', dailyLimit: 20, leftToday: 17 }

test('a question is answered, with the queries behind it', async () => {
  window.history.replaceState(null, '', '/ask')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: 'all', model: null },
    '/api/ai': aiOn,
    '/api/ask': {
      answer: '520 semis sold in DH1.\n\nMost were under £200,000.',
      answered: true,
      queries: [
        {
          sql: "select count(*) from sales where outward = 'DH1'",
          columns: ['count'],
          rows: [[520]],
          more: false,
          problem: null,
        },
        {
          sql: 'select prise from sales',
          columns: [],
          rows: [],
          more: false,
          problem: 'column "prise" does not exist',
        },
      ],
    },
  })
  render(<App />)
  expect(await screen.findByText(/17 of 20 questions and listing reads left today/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Ask the data' })).toHaveAttribute('aria-current', 'page')
  await userEvent.type(screen.getByLabelText('Your question'), 'How many semis sold in DH1?')
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))

  const answer = await screen.findByRole('region', { name: 'How many semis sold in DH1?' })
  expect(within(answer).getByText('520 semis sold in DH1.')).toBeInTheDocument()
  expect(within(answer).getByText('Most were under £200,000.')).toBeInTheDocument()
  expect(within(answer).getByText(/How this was worked out \(2 queries\)/)).toBeInTheDocument()
  expect(within(answer).getByRole('table')).toHaveTextContent('count520')
  expect(within(answer).getByText(/It failed: column "prise" does not exist/)).toBeInTheDocument()
})

test('an example question can be asked with one click', async () => {
  window.history.replaceState(null, '', '/ask')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: 'all', model: null },
    '/api/ai': aiOn,
    '/api/ask': { answer: 'Barking and Dagenham.', answered: true, queries: [] },
  })
  render(<App />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Which London boroughs had the lowest median prices?' }),
  )
  expect(await screen.findByText('Barking and Dagenham.')).toBeInTheDocument()
  expect(asked).toContain('/api/ask')
})

test('when the day is used up, the visitor is told to come back tomorrow', async () => {
  window.history.replaceState(null, '', '/ask')
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path: string) =>
      path === '/api/ask'
        ? new Response(JSON.stringify({ detail: "Today's questions have all been used. Try again tomorrow." }), {
            status: 429,
          })
        : path === '/api/ai'
          ? new Response(JSON.stringify({ ...aiOn, leftToday: 0 }))
          : new Response('', { status: 404 }),
    ),
  )
  render(<App />)
  await userEvent.type(await screen.findByLabelText('Your question'), 'How many sales in York?')
  await userEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Try again tomorrow')
})

test('where the AI features are off, the pages say so', async () => {
  window.history.replaceState(null, '', '/listing')
  fakeApi({ '/api/ai': { ...aiOn, ask: false, listing: false } })
  render(<App />)
  expect(document.title).toBe('Read a listing · House prices')
  expect(await screen.findByText("This isn't switched on yet.")).toBeInTheDocument()
  expect(screen.queryByLabelText("The listing's text")).not.toBeInTheDocument()
})

test('a listing is read into details and warning signs, linked to the home', async () => {
  window.history.replaceState(null, '', '/listing')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: 'all', model: null },
    '/api/ai': aiOn,
    '/api/listing': {
      details: {
        address: '92 Toft Hill',
        postcode: 'DL14 0JA',
        type: 'F',
        tenure: 'L',
        bedrooms: 2,
        askingPrice: 95_000,
        floorAreaSqm: 55.2,
        leaseYearsLeft: 61,
      },
      flags: [{ flag: 'short_lease', quote: '61 years remaining' }],
      home: addresses[0],
    },
  })
  render(<App />)
  await userEvent.type(
    await screen.findByLabelText("The listing's text"),
    'A two bedroom flat with 61 years remaining. '.repeat(2),
  )
  await userEvent.click(screen.getByRole('button', { name: 'Read it' }))
  const reading = await screen.findByRole('region', { name: 'What the listing says' })
  expect(reading).toHaveTextContent('Asking price£95,000')
  expect(reading).toHaveTextContent('Lease left61 years')
  expect(reading).toHaveTextContent('Short lease: “61 years remaining”')
  expect(within(reading).getByRole('link', { name: /See the estimate for 92 Toft Hill, DL14 0JA/ })).toHaveAttribute(
    'href',
    '/?home=7',
  )
})

test('an example postcode can be searched with one click', async () => {
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('button', { name: 'DL14 0JA' }))
  expect(screen.getByRole('combobox', { name: 'Postcode or address' })).toHaveValue('DL14 0JA')
  expect(await screen.findByRole('option', { name: /94 Toft Hill/ })).toBeInTheDocument()
})

test('the home page shows saved AI answers without asking the AI', async () => {
  render(<App />)
  const section = await screen.findByRole('region', { name: 'See it in action' })
  expect(within(section).getByText('Where near Durham can I buy a semi under £200k?')).toBeInTheDocument()
  expect(within(section).getAllByRole('listitem').length).toBeGreaterThanOrEqual(3)
  expect(within(section).getByText('…and two more')).toBeInTheDocument()
  expect(within(section).getByText('Shared ownership')).toBeInTheDocument()
  expect(within(section).getByRole('link', { name: /Ask your own/ })).toHaveAttribute('href', '/ask')
  expect(asked.some((p) => p.startsWith('/api/ask') || p.startsWith('/api/listing'))).toBe(false)
})

test('the ask page shows a saved answer until the visitor asks their own', async () => {
  window.history.replaceState(null, '', '/ask')
  fakeApi({
    '/api/about': { as_of: '2026-08-15', counties: 'all', model: null },
    '/api/ai': aiOn,
    '/api/ask': { answer: 'Barking and Dagenham.', answered: true, queries: [] },
  })
  render(<App />)
  expect(await screen.findByText(/An example: a saved answer from the test run/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Where near Durham can I buy a semi under £200k?' })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Which London boroughs had the lowest median prices?' }))
  expect(await screen.findByText('Barking and Dagenham.')).toBeInTheDocument()
  expect(screen.queryByText(/An example: a saved answer/)).not.toBeInTheDocument()
})
