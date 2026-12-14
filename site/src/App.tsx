import { useEffect, useState } from 'react'
import { type About, getAbout } from './api'
import { day } from './format'
import { HomeView } from './HomeView'
import { ScorecardView } from './ScorecardView'
import { Search } from './Search'

/** The chosen home is kept in the address (?home=123), so it can be shared and Back works. */
const homeFromUrl = () => {
  const id = Number(new URLSearchParams(window.location.search).get('home'))
  return Number.isInteger(id) && id > 0 ? id : null
}

/** The scorecard has its own address, /scorecard; everything else is the search. */
const onScorecard = () => window.location.pathname === '/scorecard'

export default function App() {
  const [homeId, setHomeId] = useState(homeFromUrl)
  const [about, setAbout] = useState<About | null>(null)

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

  return (
    <>
      <header>
        <h1>What would it sell for?</h1>
        <p>
          Estimates for homes in {about && about.counties !== 'all' ? place(about.counties) : 'England and Wales'}, from
          past sales.
        </p>
      </header>
      <main>
        {onScorecard() ? (
          <>
            <p>
              <a href="/">Find a home</a>
            </p>
            <ScorecardView />
          </>
        ) : (
          <>
            <Search onChoose={(address) => choose(address.id)} />
            {homeId !== null && <HomeView key={homeId} id={homeId} />}
          </>
        )}
      </main>
      <footer>
        {about && <p>Estimates as of {day(about.as_of)}.</p>}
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
