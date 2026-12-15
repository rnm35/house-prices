import { useEffect, useId, useRef, useState } from 'react'
import { type Address, searchAddresses } from './api'
import { homeType, label } from './format'

/**
 * An address box that suggests homes as you type. Works by keyboard: arrows, Enter, Escape.
 * `fill` puts text in the box from elsewhere (a district picked on the map); `n` changes each time.
 */
export function Search({
  onChoose,
  fill,
}: {
  onChoose: (address: Address) => void
  fill?: { text: string; n: number }
}) {
  const [text, setText] = useState('')
  const [found, setFound] = useState<Address[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [status, setStatus] = useState('')
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  // The address of the home just chosen fills the box; it shouldn't start a new search.
  const [chosen, setChosen] = useState('')

  // Under 3 characters, nothing is searched and earlier results are hidden.
  const query = text.trim()
  const searching = query.length >= 3 && text !== chosen

  useEffect(() => {
    if (!searching) return
    const cancel = new AbortController()
    const wait = setTimeout(async () => {
      try {
        const addresses = await searchAddresses(query, cancel.signal)
        setFound(addresses)
        setActive(-1)
        setOpen(true)
        setStatus(addresses.length ? `${addresses.length} addresses found` : 'No homes found')
      } catch (error) {
        if (!cancel.signal.aborted) setStatus("Search isn't working right now. Please try again.")
        void error
      }
    }, 250)
    return () => {
      clearTimeout(wait)
      cancel.abort()
    }
  }, [query, searching])

  // Text put in from elsewhere replaces what's typed, as soon as it arrives, then takes the focus.
  const [filled, setFilled] = useState(fill?.n)
  if (fill && fill.n !== filled) {
    setFilled(fill.n)
    setText(fill.text)
    setChosen('')
    setOpen(true)
  }
  useEffect(() => {
    if (fill) input.current?.focus()
  }, [fill])

  const showList = searching && open && found.length > 0

  const choose = (address: Address) => {
    setOpen(false)
    setChosen(label(address))
    setText(label(address))
    onChoose(address)
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' && showList) {
      e.preventDefault()
      setOpen(true)
      setActive((a) => (a + 1) % found.length)
    } else if (e.key === 'ArrowUp' && showList) {
      e.preventDefault()
      setOpen(true)
      setActive((a) => (a <= 0 ? found.length - 1 : a - 1))
    } else if (e.key === 'Enter' && showList) {
      e.preventDefault()
      choose(found[Math.max(active, 0)])
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  return (
    <form id="search" className="search" role="search" onSubmit={(e) => e.preventDefault()}>
      <label htmlFor={`${id}-input`}>Postcode or address</label>
      <input
        ref={input}
        id={`${id}-input`}
        type="text"
        role="combobox"
        autoComplete="off"
        spellCheck={false}
        placeholder="e.g. DL14 0JA or 24 Dene Terrace"
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={`${id}-list`}
        aria-activedescendant={showList && active >= 0 ? `${id}-${active}` : undefined}
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
        }}
        onKeyDown={onKeyDown}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
      />
      <ul id={`${id}-list`} role="listbox" aria-label="Matching homes" hidden={!showList}>
        {found.map((address, i) => (
          <li
            key={address.id}
            id={`${id}-${i}`}
            role="option"
            aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => choose(address)}
          >
            <span>{label(address)}</span>
            <small>{homeType(address.type)}</small>
          </li>
        ))}
      </ul>
      <p className="visually-hidden" role="status" aria-live="polite">
        {searching ? status : ''}
      </p>
      {searching && status === 'No homes found' && <p className="small">No homes found. Try a full postcode.</p>}
    </form>
  )
}
