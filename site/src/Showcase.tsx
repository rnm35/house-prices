import { Query } from './AskView'
import { FLAGS } from './flags'
import { homeType, pounds, tenure } from './format'
import { SAVED_ANSWER, SAVED_LISTING, SAVED_QUESTION, SAVED_READING, SAVED_WHEN } from './saved'

const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/
const SHOWN = 3
const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine']

/** The answer's opening and the first few lines of its list, with how many more there are. */
function shortAnswer(text: string) {
  const [opening, ...rest] = text.trim().split(/\n\s*\n/)
  const lines = (rest.find((block) => block.split('\n').some((l) => BULLET.test(l))) ?? '')
    .split('\n')
    .filter((l) => l.trim() !== '')
  const items = lines.filter((l) => BULLET.test(l)).map((l) => l.replace(BULLET, ''))
  const intro = lines.find((l) => !BULLET.test(l)) ?? null
  const more = items.length - SHOWN
  return { opening, intro, items: items.slice(0, SHOWN), more: more > 0 ? (WORDS[more] ?? String(more)) : null }
}

/** The listing's opening, cut at a word near `most` characters: the flags quote the rest. */
function listingExcerpt(text: string, most = 170) {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.length <= most ? flat : `${flat.slice(0, flat.lastIndexOf(' ', most))}…`
}

/**
 * The two AI features, shown with saved real answers rather than asking the model, so they are
 * always there, cost nothing and don't use up the day's shared allowance.
 */
export function Showcase() {
  const answer = shortAnswer(SAVED_ANSWER.answer)
  const d = SAVED_READING.details
  const facts = [
    d.bedrooms !== null && `${d.bedrooms}-bed`,
    d.type && homeType(d.type).toLowerCase(),
    d.tenure && tenure(d.tenure).toLowerCase(),
    d.askingPrice !== null && `asking ${pounds(d.askingPrice)}`,
  ].filter(Boolean)
  return (
    <section className="showcase" aria-labelledby="showcase-title">
      <h2 id="showcase-title">See it in action</h2>
      <p className="small">
        Saved answers from the test run of {SAVED_WHEN}. Nothing is sent to the AI until you ask your own.
      </p>
      <div className="showcase-grid">
        <article className="card" aria-labelledby="showcase-ask">
          <p className="showcase-label" id="showcase-ask">
            Ask the data <span className="tag">AI</span>
          </p>
          <p className="asked">{SAVED_QUESTION}</p>
          <p>{answer.opening}</p>
          {answer.intro && <p>{answer.intro}</p>}
          <ul>
            {answer.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          {answer.more && <p className="small">…and {answer.more} more</p>}
          <details>
            <summary>
              The SQL it ran ({SAVED_ANSWER.queries.length} {SAVED_ANSWER.queries.length === 1 ? 'query' : 'queries'})
            </summary>
            {SAVED_ANSWER.queries.map((query, i) => (
              <Query key={i} query={query} />
            ))}
          </details>
          <a className="go" href="/ask">
            Ask your own <span aria-hidden="true">→</span>
          </a>
        </article>
        <article className="card" aria-labelledby="showcase-listing">
          <p className="showcase-label" id="showcase-listing">
            Read a listing <span className="tag">AI</span>
          </p>
          <blockquote className="asked">“{listingExcerpt(SAVED_LISTING)}”</blockquote>
          <p>{facts.join(' · ')}</p>
          <ul className="flag-list">
            {SAVED_READING.flags.map((f) => (
              <li key={f.flag}>
                <strong>{FLAGS[f.flag] ?? f.flag}</strong>
                <span>“{f.quote}”</span>
              </li>
            ))}
          </ul>
          <p className="small">A made-up listing, written for testing.</p>
          <a className="go" href="/listing">
            Try your own <span aria-hidden="true">→</span>
          </a>
        </article>
      </div>
    </section>
  )
}
