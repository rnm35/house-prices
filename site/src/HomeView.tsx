import { Suspense, lazy, useEffect, useId, useState } from 'react'
import { type HomeAnswer, type MapInfo, NotFound, type Sale, getHome, getMap, getSimilarSales } from './api'
import {
  askingVerdict,
  change,
  distance,
  homeType,
  month,
  parsePrice,
  pounds,
  roughly,
  tenure,
  titleCase,
} from './format'

// The street map (and Leaflet, which draws it) is fetched only when a home is shown, so the home
// page loads quicker.
const SalesMap = lazy(() => import('./SalesMap').then((m) => ({ default: m.SalesMap })))

type State =
  | { kind: 'loading' }
  | { kind: 'missing' }
  | { kind: 'failed' }
  | { kind: 'ready'; home: HomeAnswer; sales: Sale[]; map: MapInfo | null }

/** One home: the estimate and range, why, an asking-price check and similar sales nearby. */
export function HomeView({ id }: { id: number }) {
  const [state, setState] = useState<State>({ kind: 'loading' })

  useEffect(() => {
    // A new home remounts this view (see App), so it always starts out loading.
    const cancel = new AbortController()
    Promise.all([getHome(id, cancel.signal), getSimilarSales(id, cancel.signal), getMap(cancel.signal)])
      .then(([home, sales, map]) => setState({ kind: 'ready', home, sales, map }))
      .catch((error: unknown) => {
        if (!cancel.signal.aborted) setState({ kind: error instanceof NotFound ? 'missing' : 'failed' })
      })
    return () => cancel.abort()
  }, [id])

  // The address in the tab's title, so tabs, history and screen readers can tell homes apart.
  const address = state.kind === 'ready' ? `${titleCase(state.home.address)}, ${state.home.postcode}` : null
  useEffect(() => {
    if (!address) return
    document.title = `${address} · House prices`
    return () => {
      document.title = 'House prices'
    }
  }, [address])

  if (state.kind === 'loading') return <p role="status">Working out the estimate…</p>
  if (state.kind === 'missing') return <p role="alert">We don't have that home. Try searching again.</p>
  if (state.kind === 'failed') return <p role="alert">Something went wrong. Please try again.</p>

  const { home, sales, map } = state
  return (
    <article className="home" aria-labelledby="home-title">
      <h2 id="home-title" tabIndex={-1}>
        {titleCase(home.address)}, {home.postcode}
      </h2>
      <p className="facts">
        {homeType(home.type)} · {tenure(home.tenure)}
      </p>
      <EstimateCard home={home} />
      <Why home={home} />
      <AskingCheck home={home} />
      {map && (
        <Suspense fallback={null}>
          <SalesMap home={home} sales={sales} map={map} />
        </Suspense>
      )}
      <SimilarSales sales={sales} />
    </article>
  )
}

function EstimateCard({ home }: { home: HomeAnswer }) {
  const { low, middle, high } = home.estimate
  // Where the middle sits along the bar, on a log scale like the model's.
  const at = (Math.log(middle) - Math.log(low)) / (Math.log(high) - Math.log(low))
  return (
    <section className="card estimate" aria-labelledby="estimate-title">
      <h3 id="estimate-title">Estimated price</h3>
      <p className="middle">{roughly(middle)}</p>
      <p>
        Likely between <strong>{roughly(low)}</strong> and <strong>{roughly(high)}</strong>
      </p>
      <div className="bar" aria-hidden="true">
        <span style={{ left: `${(at * 100).toFixed(1)}%` }} />
      </div>
      <p className="small">8 in 10 homes sell within their range.</p>
    </section>
  )
}

function Why({ home }: { home: HomeAnswer }) {
  const why = home.why
  return (
    <section className="card" aria-labelledby="why-title">
      <h3 id="why-title">Why this price?</h3>
      <ol className="steps">
        {why.startingPoint === 'last sale' && why.lastPrice !== null && why.lastSold !== null ? (
          <>
            <li>
              <div className="step">
                <span>Last sold in {month(why.lastSold)}</span>
                <strong>{pounds(why.lastPrice)}</strong>
              </div>
            </li>
            <li>
              <div className="step">
                <span>Local prices since then: {change(why.localPriceChange ?? 0)}</span>
                <strong>{roughly(why.startingPrice)}</strong>
              </div>
            </li>
          </>
        ) : (
          <li>
            <div className="step">
              <span>No earlier sale on record, so we start from the local average for this type of home</span>
              <strong>{roughly(why.startingPrice)}</strong>
            </div>
          </li>
        )}
        <li>
          <div className="step">
            <span>The model's adjustment for everything else it knows: {change(why.modelAdjustment)}</span>
            <strong>{roughly(home.estimate.middle)}</strong>
          </div>
        </li>
      </ol>
      <p className="small">The model doesn't know about the home's condition, size or changes since it last sold.</p>
    </section>
  )
}

function AskingCheck({ home }: { home: HomeAnswer }) {
  const [text, setText] = useState('')
  const id = useId()
  const asking = parsePrice(text)
  const verdict = asking === null ? null : askingVerdict(asking, home.estimate)
  return (
    <section className="card" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>Check an asking price</h3>
      <label htmlFor={`${id}-input`}>Asking price</label>
      <input
        id={`${id}-input`}
        inputMode="decimal"
        autoComplete="off"
        placeholder="e.g. £250,000"
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-describedby={`${id}-result`}
      />
      <div id={`${id}-result`} role="status" aria-live="polite">
        {verdict && (
          <p className={`verdict ${verdict.where}`}>
            <strong>{verdict.headline}.</strong> {verdict.detail}
          </p>
        )}
        {text.trim() !== '' && asking === null && <p className="small">Enter a price such as 250000 or £250k.</p>}
      </div>
    </section>
  )
}

function SimilarSales({ sales }: { sales: Sale[] }) {
  return (
    <section className="card" aria-labelledby="sales-title">
      <h3 id="sales-title">Similar homes sold nearby</h3>
      {sales.length === 0 ? (
        <p>No sales of this type of home nearby in the last two years.</p>
      ) : (
        <div className="table-scroll" tabIndex={0} role="region" aria-labelledby="sales-title">
          <table>
            <caption className="visually-hidden">Same type of home, last two years, closest first</caption>
            <thead>
              <tr>
                <th scope="col">Address</th>
                <th scope="col">Price</th>
                <th scope="col">Sold</th>
                <th scope="col">Distance</th>
              </tr>
            </thead>
            <tbody>
              {sales.map((s, i) => (
                <tr key={i}>
                  <td>
                    {titleCase(s.address)}, {s.postcode}
                  </td>
                  <td>{pounds(s.price)}</td>
                  <td>{month(s.date)}</td>
                  <td>{s.metres === null ? '—' : distance(s.metres)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
