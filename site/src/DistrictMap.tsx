import { useEffect, useMemo, useRef, useState } from 'react'
import { type DistrictMapData, getDistricts } from './api'
import { type District, SHADES, nearest, shadeOf } from './districts'
import { month, pounds, roughly } from './format'

const RADIUS = 4

/**
 * Every postcode sector (like DH5 9) as a dot at its middle, shaded by its median sale price over the last
 * year. Pointing at a dot (or tapping it) names the district; clicking it, or tapping it again,
 * starts a search there. The same figures are summed up in words for screen readers.
 */
export function DistrictMap({ onChoose }: { onChoose: (district: string) => void }) {
  const [data, setData] = useState<DistrictMapData | null>(null)
  const [active, setActive] = useState<District | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  const pointer = useRef('mouse')

  useEffect(() => {
    const cancel = new AbortController()
    getDistricts(cancel.signal).then(setData, () => setData(null))
    return () => cancel.abort()
  }, [])

  const districts = useMemo<District[]>(
    () =>
      (data?.districts ?? []).map(([name, x, y, median, sales]) => ({
        name,
        x,
        y,
        median,
        sales,
        shade: shadeOf(median, data!.bands),
      })),
    [data],
  )

  // Drawn once: re-drawing 8,000 dots on every movement of the pointer would be slow.
  const dots = useMemo(
    () => districts.map((d) => <circle key={d.name} cx={d.x} cy={d.y} r={RADIUS} fill={SHADES[d.shade]} />),
    [districts],
  )

  if (!data || districts.length === 0) return null

  const at = (e: React.PointerEvent | React.MouseEvent) => {
    const matrix = svg.current?.getScreenCTM()
    if (!matrix) return null
    const point = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse())
    return nearest(districts, point.x, point.y)
  }

  const byPrice = [...districts].sort((a, b) => b.median - a.median)
  const named = (list: District[]) => list.map((d) => `${d.name} (${roughly(d.median)})`).join(', ')
  const period = `in the year to ${month(data.to)}`

  return (
    <figure className="district-map">
      <svg
        ref={svg}
        viewBox={`${-RADIUS} ${-RADIUS} ${data.width + 2 * RADIUS} ${data.height + 2 * RADIUS}`}
        aria-hidden="true"
        onPointerDown={(e) => {
          pointer.current = e.pointerType
        }}
        onPointerMove={(e) => {
          if (e.pointerType === 'mouse') setActive(at(e))
        }}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') setActive(null)
        }}
        onClick={(e) => {
          const hit = at(e)
          if (!hit) return setActive(null)
          // On a touch screen the first tap names the district and the second searches it.
          if (pointer.current !== 'mouse' && active?.name !== hit.name) return setActive(hit)
          onChoose(hit.name)
        }}
      >
        {dots}
        {active && <circle className="active" cx={active.x} cy={active.y} r={RADIUS * 2} fill={SHADES[active.shade]} />}
      </svg>
      <p className="map-tip" aria-hidden="true">
        {active ? (
          <>
            <strong>{active.name}</strong> · median {pounds(active.median)} · {active.sales.toLocaleString('en-GB')}{' '}
            sales
          </>
        ) : (
          'Point at or tap an area to see its prices'
        )}
      </p>
      <figcaption>
        <span className="legend" aria-hidden="true">
          <span>under {roughly(data.bands[0])}</span>
          {SHADES.map((s) => (
            <span key={s} className="swatch" style={{ background: s }} />
          ))}
          <span>over {roughly(data.bands[3])}</span>
        </span>
        <span>
          Median sale price by postcode sector, {period}.
          <span className="visually-hidden">
            {' '}
            Dearest: {named(byPrice.slice(0, 3))}. Cheapest: {named(byPrice.slice(-3).reverse())}. A fifth of postcode
            sectors have a median under {roughly(data.bands[0])}, and a fifth over {roughly(data.bands[3])}.
          </span>
        </span>
      </figcaption>
    </figure>
  )
}
