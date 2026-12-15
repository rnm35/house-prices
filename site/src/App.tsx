import { useEffect, useState } from 'react'
import { type About, getAbout } from './api'
import { AskView } from './AskView'
import { DistrictMap } from './DistrictMap'
import { day } from './format'
import { HomeView } from './HomeView'
import { ListingView } from './ListingView'
import { ScorecardView } from './ScorecardView'
import { Search } from './Search'
import { Showcase } from './Showcase'

/** The chosen home is kept in the address (?home=123), so it can be shared and Back works. */
const homeFromUrl = () => {
  const id = Number(new URLSearchParams(window.location.search).get('home'))
  return Number.isInteger(id) && id > 0 ? id : null
}

/** The other pages have their own addresses; everything else is the search. */
const PAGES = ['/scorecard', '/ask', '/listing']
const otherPage = () => (PAGES.includes(window.location.pathname) ? window.location.pathname : null)

function OtherPage({ path }: { path: string }) {
  if (path === '/ask') return <AskView />
  if (path === '/listing') return <ListingView />
  return <ScorecardView />
}

const GITHUB = 'https://github.com/rnm35/house-prices'

/** Postcodes to try, for visitors who don't have one in mind: a village, a city, London. */
const EXAMPLES = [
  ['DL14 0JA', 'County Durham'],
  ['BS3 5LQ', 'Bristol'],
  ['SE15 3AX', 'London'],
] as const

/** What each page is for, shown as cards on the home page. */
const CARDS = [
  ['/ask', 'Ask the data', 'Questions about sales, answered with the SQL shown', true],
  ['/listing', 'Read a listing', "Warning signs picked out of an agent's description", true],
  ['/scorecard', 'Accuracy', "Checked against each month's new sales, in public", false],
] as const

const LINKS = [
  ['/', 'Find a home'],
  ['/ask', 'Ask the data'],
  ['/listing', 'Read a listing'],
  ['/scorecard', 'Accuracy'],
] as const

export default function App() {
  const [homeId, setHomeId] = useState(homeFromUrl)
  const [about, setAbout] = useState<About | null>(null)
  const [fill, setFill] = useState<{ text: string; n: number }>()

  useEffect(() => {
    const onBack = () => setHomeId(homeFromUrl())
    window.addEventListener('popstate', onBack)
    getAbout().then(setAbout, () => setAbout(null))
    return () => window.removeEventListener('popstate', onBack)
  }, [])

  const choose = (id: number) => {
    window.history.pushState(null, '', `?home=${id}`)
    setHomeId(id)
  }

  const page = otherPage()
  const here = page ?? '/'
  useEffect(() => {
    const name = LINKS.find(([href]) => href === page)?.[1]
    document.title = name ? `${name} · House prices` : 'House prices'
  }, [page])
  const where = about && about.counties !== 'all' ? place(about.counties) : 'England and Wales'
  const landing = !page && homeId === null
  return (
    <>
      <header className="topbar">
        {page ? (
          <h1 className="brand">
            <a href="/">House prices</a>
          </h1>
        ) : (
          <a className="brand" href="/">
            House prices
          </a>
        )}
        <nav aria-label="Pages">
          <ul>
            {LINKS.map(([href, name]) => (
              <li key={href}>
                <a href={href} aria-current={href === here ? 'page' : undefined}>
                  {name}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main>
        {page ? (
          <OtherPage path={page} />
        ) : (
          <>
            <div className={landing ? 'hero' : undefined}>
              <div>
                <h1>What would it sell for?</h1>
                <p className="lede">
                  Estimates for any home in {where}, from Land Registry sales, checked each month in public.
                </p>
                <Search fill={fill} onChoose={(address) => choose(address.id)} />
                {landing && (
                  <p className="examples">
                    Try{' '}
                    {EXAMPLES.map(([postcode, where], i) => (
                      <span key={postcode}>
                        {i > 0 && ' · '}
                        <button
                          type="button"
                          className="link"
                          onClick={() => setFill((f) => ({ text: postcode, n: (f?.n ?? 0) + 1 }))}
                        >
                          {postcode}
                        </button>{' '}
                        <span className="small">({where})</span>
                      </span>
                    ))}
                  </p>
                )}
                {landing && (
                  <dl className="numbers">
                    <div>
                      <dt>typical error, on sales it hadn't seen</dt>
                      <dd>8.8%</dd>
                    </div>
                    <div>
                      <dt>of prices inside the range</dt>
                      <dd>80%</dd>
                    </div>
                    <div>
                      <dt>sales learned from</dt>
                      <dd>30m</dd>
                    </div>
                  </dl>
                )}
              </div>
              {landing && (
                <DistrictMap onChoose={(district) => setFill((f) => ({ text: district, n: (f?.n ?? 0) + 1 }))} />
              )}
            </div>
            {landing && (
              <ul className="cards">
                {CARDS.map(([href, name, what, ai]) => (
                  <li key={href}>
                    <a href={href}>
                      <strong>
                        {name}
                        {ai && <span className="tag">AI</span>}
                      </strong>
                      <span>{what}</span>
                    </a>
                  </li>
                ))}
              </ul>
            )}
            {landing && <Showcase />}
            {homeId !== null && <HomeView key={homeId} id={homeId} />}
          </>
        )}
      </main>
      <footer>
        <p className="credit">
          Built by Manraj Sandhu · <a href={GITHUB}>Code on GitHub</a> · <a href={`${GITHUB}#readme`}>How it's built</a>
        </p>
        {about && <p>Estimates are of prices on {day(about.as_of)}.</p>}
        <p>
          Not a valuation or advice. <a href="/scorecard">How accurate it has been</a>. No cookies, no tracking:{' '}
          <a href="/privacy.html">privacy</a>.
        </p>
        <p className="small">
          Contains HM Land Registry data © Crown copyright and database right 2021. This data is licensed under the Open
          Government Licence v3.0. Contains OS data © Crown copyright and database right 2026. Contains Royal Mail data
          © Royal Mail copyright and database right 2026. Contains National Statistics data © Crown copyright and
          database right 2026.
        </p>
      </footer>
    </>
  )
}

const place = (counties: string[]) =>
  counties.map((c) => c.toLowerCase().replace(/\b\w/g, (l) => l.toUpperCase())).join(', ')
