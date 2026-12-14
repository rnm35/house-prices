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
  expect(await screen.findByText('Estimates as of 15 August 2026.')).toBeInTheDocument()
  expect(screen.getByText(/homes in County Durham/)).toBeInTheDocument()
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
