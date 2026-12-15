/** The C# API's answers. Prices are in pounds. */

export interface Address {
  id: number
  text: string
  postcode: string
  type: string
}

/** Latitude and longitude. */
export interface Position {
  lat: number
  lon: number
}

/** How to draw the map: tiles come through this site's API. */
export interface MapInfo {
  available: boolean
  tiles: string
  minZoom: number
  maxZoom: number
  attribution: string
}

export interface Estimate {
  low: number
  middle: number
  high: number
}

export interface Explanation {
  startingPoint: 'last sale' | 'local average'
  startingPrice: number
  lastPrice: number | null
  lastSold: string | null
  localPriceChange: number | null
  modelAdjustment: number
}

export interface HomeAnswer {
  id: number
  address: string
  postcode: string
  type: string
  tenure: string | null
  where: Position | null
  estimate: Estimate
  why: Explanation
}

export interface Sale {
  price: number
  date: string
  address: string
  postcode: string
  type: string
  metres: number | null
  where: Position | null
}

export interface About {
  as_of: string
  counties: string[] | 'all'
  /** The model in use, named by a hash of its files. */
  model: string | null
}

/** How close the estimates were for one group of sales. Shares are 0-1. */
export interface Score {
  group: string
  sales: number
  typicalMiss: number
  within10: number
  within20: number
  rangeRight: number
  rangeWidth: number
}

/** A model, recorded when it was first in use. */
export interface ModelRecord {
  fingerprint: string
  asOf: string
  firstSeen: string
}

/** One monthly Land Registry file, scored. */
export interface ReleaseScores {
  released: string
  fingerprint: string
  asOf: string
  rows: number
  additions: number
  counted: number
  scored: number
  scoredAt: string
  scores: Score[]
}

export interface Scorecard {
  models: ModelRecord[]
  releases: ReleaseScores[]
}

export class NotFound extends Error {}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, headers: { Accept: 'application/json' } })
  if (response.status === 404) throw new NotFound(path)
  if (!response.ok) throw new Error(`${path} gave ${response.status}`)
  return (await response.json()) as T
}

export const searchAddresses = (query: string, signal?: AbortSignal) =>
  get<Address[]>(`/api/addresses?q=${encodeURIComponent(query)}&limit=10`, signal)

export const getHome = (id: number, signal?: AbortSignal) => get<HomeAnswer>(`/api/homes/${id}`, signal)

export const getSimilarSales = (id: number, signal?: AbortSignal) =>
  get<Sale[]>(`/api/homes/${id}/similar-sales`, signal)

/** Map settings, or null if there is no map (no key set, or the request failed). */
export const getMap = (signal?: AbortSignal) =>
  get<MapInfo>('/api/map', signal).then(
    (map) => (map.available ? map : null),
    () => null,
  )

export const getAbout = (signal?: AbortSignal) => get<About>('/api/about', signal)

export const getScorecard = (signal?: AbortSignal) => get<Scorecard>('/api/scorecard', signal)

/** The AI features: whether each is on here, and how many uses are left today for everyone. */
export interface AiStatus {
  ask: boolean
  listing: boolean
  model: string
  dailyLimit: number
  leftToday: number
}

/** A query the model ran: the first rows it gave, or why it failed. */
export interface QueryRun {
  sql: string
  columns: string[]
  rows: (string | number | boolean | null)[][]
  more: boolean
  problem: string | null
}

export interface AskAnswer {
  answer: string
  queries: QueryRun[]
  answered: boolean
}

export interface ListingDetails {
  address: string | null
  postcode: string | null
  type: string | null
  tenure: string | null
  bedrooms: number | null
  askingPrice: number | null
  floorAreaSqm: number | null
  leaseYearsLeft: number | null
}

export interface ListingReading {
  details: ListingDetails
  flags: { flag: string; quote: string }[]
  /** The loaded home the listing is for, if its address and postcode found one. */
  home: Address | null
}

/** A refusal the visitor should read: the daily limit, too many tries, a question too short. */
export class AiProblem extends Error {}

async function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    method: 'POST',
    signal,
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (response.ok) return (await response.json()) as T
  throw new AiProblem(await problemText(response))
}

async function problemText(response: Response): Promise<string> {
  if (response.status === 429) {
    const detail = await response
      .json()
      .then((p: { detail?: string }) => p.detail)
      .catch(() => undefined)
    return detail ?? "You've asked a lot in the last hour. Please try again later."
  }
  if (response.status === 400) return 'Please write a little more.'
  if (response.status === 503) return "This isn't switched on yet."
  return 'Something went wrong. Please try again later.'
}

export const getAiStatus = (signal?: AbortSignal) => get<AiStatus>('/api/ai', signal)

export const askTheData = (question: string, signal?: AbortSignal) => post<AskAnswer>('/api/ask', { question }, signal)

export const readListing = (text: string, signal?: AbortSignal) =>
  post<ListingReading>('/api/listing', { text }, signal)

/** The home page's map: [district, x, y, median price, sales] on a grid width wide, y downwards. */
export type DistrictMapData = {
  from: string
  to: string
  width: number
  height: number
  bands: number[]
  districts: [string, number, number, number, number][]
}

export const getDistricts = (signal?: AbortSignal) => get<DistrictMapData>('/districts.json', signal)
