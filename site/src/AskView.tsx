import { type FormEvent, useEffect, useId, useState } from 'react'
import { type AiStatus, type AskAnswer, type QueryRun, AiProblem, askTheData, getAiStatus } from './api'
import { SAVED_ANSWER, SAVED_QUESTION, SAVED_WHEN } from './saved'

const EXAMPLES = [
  'Where near Durham can I buy a semi under £200k?',
  'Which London boroughs had the lowest median prices?',
  'Is a flat cheaper in Manchester or Liverpool?',
  'How many new-build homes sold in Milton Keynes?',
]

type State =
  | { kind: 'idle' }
  | { kind: 'working' }
  | { kind: 'failed'; message: string }
  | { kind: 'answered'; question: string; answer: AskAnswer }

/** "Ask the data": a question in words, answered by an AI model that writes and runs SQL. */
export function AskView() {
  const id = useId()
  const [status, setStatus] = useState<AiStatus | null>(null)
  const [question, setQuestion] = useState('')
  const [state, setState] = useState<State>({ kind: 'idle' })

  useEffect(() => {
    const cancel = new AbortController()
    getAiStatus(cancel.signal).then(setStatus, () => setStatus(null))
    return () => cancel.abort()
  }, [])

  const ask = async (text: string) => {
    const asked = text.trim()
    if (asked.length < 5 || state.kind === 'working') return
    setState({ kind: 'working' })
    try {
      setState({ kind: 'answered', question: asked, answer: await askTheData(asked) })
    } catch (error) {
      const message = error instanceof AiProblem ? error.message : 'Something went wrong. Please try again later.'
      setState({ kind: 'failed', message })
    }
    getAiStatus().then(setStatus, () => undefined)
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void ask(question)
  }

  const off = status !== null && !status.ask
  return (
    <article className="ai" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>Ask the data</h2>
      <p>
        Ask about the homes sold in England and Wales from June 2024 to May 2026. An AI model looks up the answer in the
        Land Registry's sales and shows you how it worked it out.
      </p>
      {off ? (
        <p role="status">This isn't switched on yet.</p>
      ) : (
        <>
          <form onSubmit={submit}>
            <label htmlFor={`${id}-question`}>Your question</label>
            <div className="ask-row">
              <input
                id={`${id}-question`}
                value={question}
                maxLength={300}
                placeholder="e.g. What did semis sell for in York?"
                onChange={(e) => setQuestion(e.target.value)}
              />
              <button type="submit" disabled={state.kind === 'working' || question.trim().length < 5}>
                Ask
              </button>
            </div>
          </form>
          <p className="small">
            Or try:{' '}
            {EXAMPLES.map((example, i) => (
              <span key={example}>
                {i > 0 && ' · '}
                <button
                  type="button"
                  className="link"
                  disabled={state.kind === 'working'}
                  onClick={() => {
                    setQuestion(example)
                    void ask(example)
                  }}
                >
                  {example}
                </button>
              </span>
            ))}
          </p>
          {status && (
            <p className="small">
              {status.leftToday} of {status.dailyLimit} questions and listing reads left today, shared by everyone.
            </p>
          )}
        </>
      )}
      {/* Always on the page, so screen readers announce each change of its text. */}
      <p role="status" className={state.kind === 'working' ? undefined : 'visually-hidden'}>
        {state.kind === 'working'
          ? 'Working it out… this can take half a minute.'
          : state.kind === 'answered'
            ? 'The answer is below.'
            : ''}
      </p>
      {state.kind === 'failed' && <p role="alert">{state.message}</p>}
      {state.kind === 'answered' && <Answer question={state.question} answer={state.answer} />}
      {state.kind === 'idle' && (
        <Answer
          question={SAVED_QUESTION}
          answer={SAVED_ANSWER}
          note={`An example: a saved answer from the test run of ${SAVED_WHEN}. Ask your own above.`}
        />
      )}
      <p className="small">
        Answers are written by an AI model (Claude, from Anthropic) and can be wrong: check the figures against the
        queries below them. What you type is sent to Anthropic to answer it; see <a href="/privacy.html">privacy</a>.
      </p>
    </article>
  )
}

const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/

/**
 * The model's plain-text answer: blank lines split paragraphs, lines starting "- " (or "1.")
 * become a list, and other line breaks are kept.
 */
export function AnswerText({ text }: { text: string }) {
  return text
    .trim()
    .split(/\n\s*\n/)
    .map((block, i) => {
      const lines = block.split('\n').filter((line) => line.trim() !== '')
      const items = lines.filter((line) => BULLET.test(line))
      if (items.length === 0)
        return (
          <p key={i} className="answer-text">
            {block}
          </p>
        )
      const intro = lines.slice(0, lines.indexOf(items[0]))
      return (
        <div key={i}>
          {intro.length > 0 && <p className="answer-text">{intro.join('\n')}</p>}
          <ul>
            {lines.slice(intro.length).map((line, j) => (
              <li key={j}>{line.replace(BULLET, '')}</li>
            ))}
          </ul>
        </div>
      )
    })
}

function Answer({ question, answer, note }: { question: string; answer: AskAnswer; note?: string }) {
  const id = useId()
  return (
    <section className="card" aria-labelledby={`${id}-title`}>
      {note && <p className="small saved-note">{note}</p>}
      <h3 id={`${id}-title`}>{question}</h3>
      <AnswerText text={answer.answer} />
      {answer.queries.length > 0 && (
        <details>
          <summary>
            How this was worked out ({answer.queries.length} {answer.queries.length === 1 ? 'query' : 'queries'})
          </summary>
          {answer.queries.map((query, i) => (
            <Query key={i} query={query} />
          ))}
        </details>
      )}
    </section>
  )
}

export function Query({ query }: { query: QueryRun }) {
  return (
    <div className="query">
      <pre>
        <code>{query.sql}</code>
      </pre>
      {query.problem ? (
        <p className="small">It failed: {query.problem}</p>
      ) : query.rows.length === 0 ? (
        <p className="small">No rows.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                {query.columns.map((c, i) => (
                  <th key={i} scope="col">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {query.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((value, c) => (
                    <td key={c}>{cell(value)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {query.more && <p className="small">Only the first {query.rows.length} rows are shown.</p>}
        </div>
      )}
    </div>
  )
}

// Grouped from five digits, so years stay 2025 and prices read £245,800.
const number = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2, useGrouping: 'min2' })

const cell = (value: string | number | boolean | null) =>
  value === null ? '' : typeof value === 'number' ? number.format(value) : String(value)
