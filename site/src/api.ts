/** The C# API's answers. Prices are in pounds. */

export interface Address {
  id: number
  text: string
  postcode: string
  type: string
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
}

export interface About {
  as_of: string
  counties: string[] | 'all'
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

export const getAbout = (signal?: AbortSignal) => get<About>('/api/about', signal)
