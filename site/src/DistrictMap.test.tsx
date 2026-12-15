import { render, screen } from '@testing-library/react'
import { DistrictMap } from './DistrictMap'
import { nearest, shadeOf } from './districts'

const at = (name: string, x: number, y: number) => ({ name, x, y, median: 1, sales: 1, shade: 0 })

test('a median is shaded by which fifth of districts it falls in', () => {
  const bands = [200_000, 250_000, 300_000, 400_000]
  expect(shadeOf(150_000, bands)).toBe(0)
  expect(shadeOf(200_000, bands)).toBe(0)
  expect(shadeOf(260_000, bands)).toBe(2)
  expect(shadeOf(900_000, bands)).toBe(4)
})

test('pointing near a dot picks the closest district, and pointing at nothing picks none', () => {
  const districts = [at('DH5', 100, 100), at('DH4', 120, 100)]
  expect(nearest(districts, 104, 102)?.name).toBe('DH5')
  expect(nearest(districts, 117, 99)?.name).toBe('DH4')
  expect(nearest(districts, 400, 400)).toBeNull()
})

test('the map sums up its prices in words for screen readers', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            from: '2025-10-31',
            to: '2026-10-30',
            width: 1000,
            height: 1200,
            bands: [210_000, 265_000, 330_000, 435_000],
            districts: [
              ['DH5', 600, 300, 128_000, 312],
              ['SW3', 800, 1000, 1_650_000, 410],
              ['CF43', 300, 1000, 120_000, 200],
              ['TS1', 650, 350, 75_000, 150],
            ],
          }),
        ),
    ),
  )
  render(<DistrictMap onChoose={() => {}} />)
  expect(
    await screen.findByText(/Median sale price by postcode district, October 2025 to October 2026/),
  ).toBeInTheDocument()
  expect(
    screen.getByText(/Dearest: SW3 \(£1,650,000\), DH5 \(£128,000\), CF43 \(£120,000\)\. Cheapest: TS1 \(£75,000\)/),
  ).toBeInTheDocument()
})
