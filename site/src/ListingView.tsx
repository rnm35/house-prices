import { type FormEvent, useEffect, useId, useState } from 'react'
import { type AiStatus, type ListingReading, AiProblem, getAiStatus, readListing } from './api'
import { homeType, label, pounds, tenure } from './format'

/** What each warning sign means, in the words shown beside it. */
const FLAGS: Record<string, string> = {
  short_lease: 'Short lease',
  shared_ownership: 'Shared ownership',
  retirement: 'Retirement home',
  auction: 'Sold by auction',
  cash_buyers_only: 'Cash buyers only',
  non_standard_construction: 'Non-standard construction',
  needs_work: 'Needs work',
  high_ground_rent: 'High or rising ground rent',
  high_service_charge: 'High service charge',
  cladding: 'Cladding or EWS1',
  flood_risk: 'Flood risk',
  japanese_knotweed: 'Japanese knotweed',
  occupancy_restriction: 'Occupancy restriction',
  sitting_tenant: 'Sitting tenant',
}

const MOST = 8000

type State =
  | { kind: 'idle' }
  | { kind: 'working' }
  | { kind: 'failed'; message: string }
  | { kind: 'read'; reading: ListingReading }

/** "Read a listing": an AI model picks the details and warning signs out of a pasted listing. */
export function ListingView() {
  const id = useId()
  const [status, setStatus] = useState<AiStatus | null>(null)
  const [text, setText] = useState('')
  const [state, setState] = useState<State>({ kind: 'idle' })

  useEffect(() => {
    const cancel = new AbortController()
    getAiStatus(cancel.signal).then(setStatus, () => setStatus(null))
    return () => cancel.abort()
  }, [])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (text.trim().length < 50 || state.kind === 'working') return
    setState({ kind: 'working' })
    try {
      setState({ kind: 'read', reading: await readListing(text.trim()) })
    } catch (error) {
      const message = error instanceof AiProblem ? error.message : 'Something went wrong. Please try again later.'
      setState({ kind: 'failed', message })
    }
    getAiStatus().then(setStatus, () => undefined)
  }

  const off = status !== null && !status.listing
  return (
    <article className="ai" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>Read a listing</h2>
      <p>
        Paste the description from an estate agent's listing. An AI model picks out the details and any warning signs,
        such as a short lease or a cash-only sale, and finds the home's estimate if it can.
      </p>
      {off ? (
        <p role="status">This isn't switched on yet.</p>
      ) : (
        <form onSubmit={submit}>
          <label htmlFor={`${id}-text`}>The listing's text</label>
          <textarea
            id={`${id}-text`}
            rows={10}
            maxLength={MOST}
            aria-describedby={`${id}-count`}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <p className="small" id={`${id}-count`}>
            {text.length.toLocaleString('en-GB')} of {MOST.toLocaleString('en-GB')} characters (at least 50).
            {status && ` ${status.leftToday} of ${status.dailyLimit} uses left today, shared by everyone.`}
          </p>
          <button type="submit" disabled={state.kind === 'working' || text.trim().length < 50}>
            Read it
          </button>
        </form>
      )}
      {/* Always on the page, so screen readers announce each change of its text. */}
      <p role="status" className={state.kind === 'working' ? undefined : 'visually-hidden'}>
        {state.kind === 'working' ? 'Reading the listing…' : state.kind === 'read' ? 'What was found is below.' : ''}
      </p>
      {state.kind === 'failed' && <p role="alert">{state.message}</p>}
      {state.kind === 'read' && <Reading reading={state.reading} />}
      <p className="small">
        Read by an AI model (Claude, from Anthropic), which can miss or misread things: check the listing itself.
        Warning signs are shown for you to look into; they don't change the estimate. The text is sent to Anthropic to
        read it; see <a href="/privacy.html">privacy</a>.
      </p>
    </article>
  )
}

function Reading({ reading }: { reading: ListingReading }) {
  const id = useId()
  const d = reading.details
  const rows: [string, string | null][] = [
    ['Address', d.address],
    ['Postcode', d.postcode],
    ['Type', d.type && homeType(d.type)],
    ['Tenure', d.tenure && tenure(d.tenure)],
    ['Bedrooms', d.bedrooms === null ? null : String(d.bedrooms)],
    ['Asking price', d.askingPrice === null ? null : pounds(d.askingPrice)],
    ['Floor area', d.floorAreaSqm === null ? null : `${d.floorAreaSqm} m²`],
    ['Lease left', d.leaseYearsLeft === null ? null : `${d.leaseYearsLeft} years`],
  ]
  return (
    <section className="card" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>What the listing says</h3>
      <dl className="facts-list">
        {rows
          .filter(([, value]) => value !== null)
          .map(([name, value]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </div>
          ))}
      </dl>
      <h4>Warning signs</h4>
      {reading.flags.length === 0 ? (
        <p>None found.</p>
      ) : (
        <ul className="flags">
          {reading.flags.map((f) => (
            <li key={f.flag}>
              <strong>{FLAGS[f.flag] ?? f.flag}</strong>: “{f.quote}”
            </li>
          ))}
        </ul>
      )}
      {reading.home ? (
        <p>
          <a href={`/?home=${reading.home.id}`}>See the estimate for {label(reading.home)}</a>
        </p>
      ) : (
        <p className="small">
          The home wasn't found from the listing's address. <a href="/">Search for it</a> to see its estimate.
        </p>
      )}
    </section>
  )
}
