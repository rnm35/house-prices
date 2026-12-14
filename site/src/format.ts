/** Turning the API's numbers into words. */

import type { Address } from './api'

const TYPES: Record<string, string> = {
  D: 'Detached',
  S: 'Semi-detached',
  T: 'Terraced',
  F: 'Flat',
}

export const homeType = (code: string) => TYPES[code] ?? 'Other'

export const tenure = (code: string | null) =>
  code === 'F' ? 'Freehold' : code === 'L' ? 'Leasehold' : 'Tenure unknown'

const whole = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP', maximumFractionDigits: 0 })

/** An exact price, as sold: £180,000. */
export const pounds = (price: number) => whole.format(price)

/** An estimate, rounded so it doesn't claim more precision than it has: £261,000. */
export const roughly = (price: number) => {
  const step = price >= 1_000_000 ? 10_000 : 1_000
  return whole.format(Math.round(price / step) * step)
}

/** +40%, −4%. */
export const change = (fraction: number) => {
  const percent = Math.round(fraction * 100)
  return percent > 0 ? `+${percent}%` : percent < 0 ? `−${-percent}%` : 'no change'
}

/** "June 2017" from "2017-06-23". */
export const month = (date: string) =>
  new Date(`${date}T12:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })

/** "15 August 2026". */
export const day = (date: string) =>
  new Date(`${date}T12:00:00Z`).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  })

/** "59 m" or "1.2 km". */
export const distance = (metres: number) =>
  metres < 1000 ? `${Math.round(metres / 10) * 10 || Math.round(metres)} m` : `${(metres / 1000).toFixed(1)} km`

export interface AskingVerdict {
  where: 'below' | 'within' | 'above'
  headline: string
  detail: string
}

/**
 * Where an asking price sits against the estimate. The range is meant to hold the sale price 80%
 * of the time, so about 1 in 10 homes sells below it and 1 in 10 above.
 */
export function askingVerdict(asking: number, estimate: { low: number; middle: number; high: number }): AskingVerdict {
  const fromMiddle = asking / estimate.middle - 1
  const words = `${Math.round(Math.abs(fromMiddle) * 100)}% ${fromMiddle >= 0 ? 'above' : 'below'}`
  if (asking < estimate.low)
    return {
      where: 'below',
      headline: 'Below the range',
      detail: `${words} our estimate. Only about 1 in 10 homes like this sells for less: worth asking why.`,
    }
  if (asking > estimate.high)
    return {
      where: 'above',
      headline: 'Above the range',
      detail: `${words} our estimate. Only about 1 in 10 homes like this sells for more.`,
    }
  return {
    where: 'within',
    headline: 'Within the range',
    detail: Math.abs(fromMiddle) < 0.005 ? 'Right at our estimate.' : `${words} our estimate, which is usual.`,
  }
}

/** "£250,000", "250k", "250000" or "£1.2m" as pounds; null if it isn't a price. */
export function parsePrice(text: string): number | null {
  const match = text
    .trim()
    .toLowerCase()
    .replace(/[£,\s]/g, '')
    .match(/^(\d+(?:\.\d+)?)(k|m)?$/)
  if (!match) return null
  const value = Number(match[1]) * (match[2] === 'm' ? 1_000_000 : match[2] === 'k' ? 1_000 : 1)
  return value >= 1_000 && value < 100_000_000 ? value : null
}

/** "24 DENE TERRACE, DL17 0HT", in title case. */
export const label = (a: Address) => `${titleCase(a.text)}, ${a.postcode}`

export const titleCase = (text: string) =>
  text.toLowerCase().replace(/(^|[\s,-])([a-z])/g, (_, before: string, letter: string) => before + letter.toUpperCase())
