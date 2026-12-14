import { askingVerdict, change, distance, label, month, parsePrice, roughly, titleCase } from './format'

const estimate = { low: 212_000, middle: 261_000, high: 336_000 }

test('estimates are rounded so they claim no false precision', () => {
  expect(roughly(261_016.83)).toBe('£261,000')
  expect(roughly(1_234_567)).toBe('£1,230,000')
})

test('changes read naturally', () => {
  expect(change(0.3953)).toBe('+40%')
  expect(change(-0.04)).toBe('−4%')
  expect(change(0.001)).toBe('no change')
})

test('dates and distances', () => {
  expect(month('2017-06-23')).toBe('June 2017')
  expect(distance(59)).toBe('60 m')
  expect(distance(4)).toBe('4 m')
  expect(distance(1450)).toBe('1.4 km')
})

test.each([
  ['£250,000', 250_000],
  ['250000', 250_000],
  ['250k', 250_000],
  ['£1.2m', 1_200_000],
  [' 199,950 ', 199_950],
  ['', null],
  ['abc', null],
  ['12', null],
])('reads the asking price %j', (text, expected) => {
  expect(parsePrice(text)).toBe(expected)
})

test('an asking price is placed against the range', () => {
  expect(askingVerdict(200_000, estimate).where).toBe('below')
  expect(askingVerdict(350_000, estimate).where).toBe('above')
  const within = askingVerdict(275_000, estimate)
  expect(within.where).toBe('within')
  expect(within.detail).toMatch(/^5% above our estimate/)
  expect(askingVerdict(261_000, estimate).detail).toBe('Right at our estimate.')
  expect(askingVerdict(250_000, estimate).detail).toMatch(/^4% below/)
})

test('addresses are shown in title case with the postcode', () => {
  expect(titleCase('FLAT 2, 24 DENE TERRACE')).toBe('Flat 2, 24 Dene Terrace')
  expect(titleCase("ST JOHN'S ROAD")).toBe("St John's Road")
  expect(label({ id: 1, text: '92 TOFT HILL', postcode: 'DL14 0JA', type: 'D' })).toBe('92 Toft Hill, DL14 0JA')
})
