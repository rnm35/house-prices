import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef } from 'react'
import type { HomeAnswer, MapInfo, Sale } from './api'
import { month, pounds, titleCase } from './format'

/**
 * The home and the similar sales nearby. Pans with the arrow keys and zooms with + and −; the
 * table below gives the same sales in words.
 */
export function SalesMap({ home, sales, map }: { home: HomeAnswer; sales: Sale[]; map: MapInfo }) {
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!box.current || !home.where) return
    const here: L.LatLngTuple = [home.where.lat, home.where.lon]
    const view = L.map(box.current, { minZoom: map.minZoom, maxZoom: map.maxZoom, scrollWheelZoom: false })
    view.attributionControl.setPrefix(false)
    L.tileLayer(map.tiles, { minZoom: map.minZoom, maxZoom: map.maxZoom, attribution: map.attribution }).addTo(view)

    const placed = sales.filter((s) => s.where !== null)
    for (const s of placed) {
      L.circleMarker([s.where!.lat, s.where!.lon], {
        radius: 7,
        color: '#ffffff',
        weight: 2,
        fillColor: '#8f560e',
        fillOpacity: 0.9,
      })
        .bindTooltip(`${titleCase(s.address)}: ${pounds(s.price)}, ${month(s.date)}`)
        .addTo(view)
    }
    L.circleMarker(here, { radius: 9, color: '#ffffff', weight: 3, fillColor: '#1d2733', fillOpacity: 1 })
      .bindTooltip('This home')
      .addTo(view)

    const points = [here, ...placed.map((s): L.LatLngTuple => [s.where!.lat, s.where!.lon])]
    if (points.length > 1) view.fitBounds(L.latLngBounds(points), { padding: [24, 24], maxZoom: map.maxZoom })
    else view.setView(here, 15)
    return () => {
      view.remove()
    }
  }, [home, sales, map])

  if (!home.where) return null
  return (
    <section className="card" aria-labelledby="map-title">
      <h3 id="map-title">On the map</h3>
      <div ref={box} className="map" role="region" aria-label="Map of this home and similar sales nearby" />
      <p className="small">
        <span className="key home-dot" aria-hidden="true" /> This home{' '}
        <span className="key sale-dot" aria-hidden="true" /> Similar sales, listed below
      </p>
    </section>
  )
}
