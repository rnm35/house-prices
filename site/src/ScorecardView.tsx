import { useEffect, useState } from 'react'
import { type ReleaseScores, type Scorecard, type Score, getScorecard } from './api'
import { day, month, titleCase } from './format'

type State = { kind: 'loading' } | { kind: 'failed' } | { kind: 'ready'; scorecard: Scorecard }

/** 7.8% */
const percent = (share: number) => `${(share * 100).toFixed(1)}%`

/** How the estimates did against each month's newly registered sales. */
export function ScorecardView() {
  const [state, setState] = useState<State>({ kind: 'loading' })

  useEffect(() => {
    const cancel = new AbortController()
    getScorecard(cancel.signal).then(
      (scorecard) => setState({ kind: 'ready', scorecard }),
      () => {
        if (!cancel.signal.aborted) setState({ kind: 'failed' })
      },
    )
    return () => cancel.abort()
  }, [])

  return (
    <article className="scorecard" aria-labelledby="scorecard-title">
      <h2 id="scorecard-title">How accurate are the estimates?</h2>
      <p>
        Every month HM Land Registry publishes the sales registered in the month before. Each estimate this site shows
        is compared with what the home then sold for. The model in use is recorded before each file comes out, and
        nothing is changed after seeing the results.
      </p>
      {state.kind === 'loading' && <p role="status">Loading the scorecard…</p>}
      {state.kind === 'failed' && <p role="alert">Something went wrong. Please try again.</p>}
      {state.kind === 'ready' && <Results scorecard={state.scorecard} />}
    </article>
  )
}

function Results({ scorecard }: { scorecard: Scorecard }) {
  const [latest] = scorecard.releases
  const model = scorecard.models.at(-1)
  if (!latest)
    return (
      <>
        <p>
          No monthly file has been scored yet. Land Registry publishes one on the 20th working day of each month, and
          the first is scored as soon as it appears.
        </p>
        {model && (
          <p className="small">
            Model in use: <code>{model.fingerprint}</code>, with estimates as of {day(model.asOf)}, recorded on{' '}
            {day(model.firstSeen.slice(0, 10))}.
          </p>
        )}
      </>
    )

  const all = latest.scores.find((s) => s.group === 'all homes')
  return (
    <>
      {all && (
        <section className="card" aria-labelledby="latest-title">
          <h3 id="latest-title">Latest: the file published {day(latest.released)}</h3>
          <dl className="headline">
            <div>
              <dt>Typical miss</dt>
              <dd>{percent(all.typicalMiss)}</dd>
            </div>
            <div>
              <dt>Sold within the range</dt>
              <dd>{percent(all.rangeRight)}</dd>
            </div>
            <div>
              <dt>Range width</dt>
              <dd>{percent(all.rangeWidth)}</dd>
            </div>
          </dl>
          <p className="small">
            Half the estimates were closer than the typical miss. The range is meant to hold 8 in 10 sale prices.{' '}
            {all.sales.toLocaleString('en-GB')} sales scored: {latest.counted.toLocaleString('en-GB')} of the{' '}
            {latest.additions.toLocaleString('en-GB')} new sales were ordinary sales of existing homes made after{' '}
            {month(latest.asOf)}, and the site already knew {percent(latest.scored / Math.max(latest.counted, 1))} of
            those homes. Estimates from model <code>{latest.fingerprint}</code>.
          </p>
        </section>
      )}
      {scorecard.releases.length > 1 && <OverTime releases={scorecard.releases} />}
      <Breakdown scores={latest.scores} />
    </>
  )
}

function OverTime({ releases }: { releases: ReleaseScores[] }) {
  return (
    <section aria-labelledby="over-time-title">
      <h3 id="over-time-title">Month by month</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">File published</th>
              <th scope="col">Sales</th>
              <th scope="col">Typical miss</th>
              <th scope="col">Within range</th>
              <th scope="col">Model</th>
            </tr>
          </thead>
          <tbody>
            {releases.map((r) => {
              const all = r.scores.find((s) => s.group === 'all homes')
              return (
                <tr key={r.released}>
                  <th scope="row">{day(r.released)}</th>
                  <td>{r.scored.toLocaleString('en-GB')}</td>
                  <td>{all ? percent(all.typicalMiss) : '–'}</td>
                  <td>{all ? percent(all.rangeRight) : '–'}</td>
                  <td>
                    <code>{r.fingerprint.slice(0, 8)}</code>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** "sold 2026-09" as "Sold in September 2026", "county: GREATER LONDON" as "Greater London". */
const groupName = (group: string) =>
  group.startsWith('sold ')
    ? `Sold in ${month(`${group.slice(5)}-01`)}`
    : group.startsWith('county: ')
      ? titleCase(group.slice(8))
      : capitalise(group.replace(/^estimate/, 'estimated').replace(/(\d+)k/g, '£$1k'))

const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

function Breakdown({ scores }: { scores: Score[] }) {
  const sections: [string, Score[]][] = [
    ['By type of home', scores.filter((s) => ['detached', 'semi-detached', 'terraced', 'flat'].includes(s.group))],
    ['By estimate', scores.filter((s) => s.group.startsWith('estimate'))],
    ['By month sold', scores.filter((s) => s.group.startsWith('sold '))],
    ['By county (300 sales or more)', scores.filter((s) => s.group.startsWith('county: '))],
  ]
  return (
    <section aria-labelledby="breakdown-title">
      <h3 id="breakdown-title">Where it does better and worse</h3>
      <p className="small">
        Estimates stay as they were until the next load, so later months also show how much prices moved since.
      </p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Group</th>
              <th scope="col">Sales</th>
              <th scope="col">Typical miss</th>
              <th scope="col">Within range</th>
            </tr>
          </thead>
          {sections
            .filter(([, rows]) => rows.length > 0)
            .map(([title, rows]) => (
              <tbody key={title}>
                <tr>
                  <th scope="rowgroup" colSpan={4} className="group-title">
                    {title}
                  </th>
                </tr>
                {rows.map((s) => (
                  <tr key={s.group}>
                    <th scope="row">{groupName(s.group)}</th>
                    <td>{s.sales.toLocaleString('en-GB')}</td>
                    <td>{percent(s.typicalMiss)}</td>
                    <td>{percent(s.rangeRight)}</td>
                  </tr>
                ))}
              </tbody>
            ))}
        </table>
      </div>
    </section>
  )
}
