import React, { useEffect, useId, useRef, useState } from 'react'
import { gameService } from '../services/gameService'

interface CollegeInputProps {
  // Return false (or throw) to keep the typed text, e.g. when the request
  // failed. Anything else clears the input.
  onSubmit: (guessedCollege: string) => void | boolean | Promise<void | boolean>
  disabled?: boolean
  submitLabel?: string
  // Optional secondary action rendered next to the submit button (e.g. Skip)
  extraAction?: React.ReactNode
  // Guesses already made this round; re-submitting one is blocked with a
  // message instead of burning a guess.
  previousGuesses?: string[]
  // Bump to play the "wrong" shake, e.g. the number of wrong guesses so far.
  shakeKey?: number
}

// Phones and tablets: the on-screen keyboard covers everything below the
// input, so suggestions open upward (see GameBoard.css) and we show fewer.
const isTouch = () =>
  typeof window !== 'undefined' && window.matchMedia('(pointer: coarse)').matches

const normalize = (s: string) => s.trim().toLowerCase()

/** Colleges containing `q` (already normalized), prefix matches first. */
function matchColleges(colleges: string[], q: string): string[] {
  if (!q) return []
  const matches = colleges.filter((c) => c.toLowerCase().includes(q))
  matches.sort(
    (a, b) => Number(!a.toLowerCase().startsWith(q)) - Number(!b.toLowerCase().startsWith(q))
  )
  return matches.slice(0, isTouch() ? 5 : 8)
}

/** Wrap the matched part of a suggestion in <mark>. */
function highlight(text: string, query: string) {
  const i = text.toLowerCase().indexOf(query)
  if (!query || i < 0) return text
  return (
    <>
      {text.slice(0, i)}
      <mark>{text.slice(i, i + query.length)}</mark>
      {text.slice(i + query.length)}
    </>
  )
}

/**
 * College name input with type-ahead suggestions, following the ARIA 1.2
 * combobox pattern: Up/Down move through suggestions, Enter picks the
 * highlighted one and submits it, Escape closes the list. The full college
 * list is fetched once (cached in gameService) and filtered client-side, so
 * typing never hits the network.
 */
const CollegeInput: React.FC<CollegeInputProps> = ({
  onSubmit,
  disabled = false,
  submitLabel = 'Guess',
  extraAction,
  previousGuesses = [],
  shakeKey = 0,
}) => {
  const [inputValue, setInputValue] = useState('')
  const [suggestions, setSuggestions] = useState<string[]>([])
  const [active, setActive] = useState(-1)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [shaking, setShaking] = useState(false)
  const allColleges = useRef<string[]>([])
  const inputRef = useRef<HTMLInputElement>(null)
  const listId = useId()
  const noticeId = useId()

  const isDisabled = disabled || busy

  // Autofocus on desktop only: on phones it would pop the keyboard over the
  // player card before the user has even looked at it.
  useEffect(() => {
    if (!isDisabled && !isTouch()) inputRef.current?.focus()
  }, [isDisabled])

  useEffect(() => {
    gameService
      .getAllColleges()
      .then((colleges) => {
        allColleges.current = colleges
        // Typed before the list arrived (slow connection): show matches now
        // rather than only after the next keystroke.
        const input = inputRef.current
        if (input && input.value && document.activeElement === input) {
          setSuggestions(matchColleges(colleges, normalize(input.value)))
        }
      })
      .catch((err) => console.error('Error loading college list', err))
  }, [])

  useEffect(() => {
    if (shakeKey === 0) return
    setShaking(true)
    const id = window.setTimeout(() => setShaking(false), 450)
    return () => window.clearTimeout(id)
  }, [shakeKey])

  const closeList = () => {
    setSuggestions([])
    setActive(-1)
  }

  const submit = async (raw: string) => {
    const value = raw.trim()
    if (!value || isDisabled) return
    if (previousGuesses.some((g) => normalize(g) === normalize(value))) {
      setNotice(`You already guessed ${value}.`)
      setShaking(true)
      window.setTimeout(() => setShaking(false), 450)
      return
    }
    setNotice(null)
    closeList()
    setBusy(true)
    try {
      const result = await onSubmit(value)
      if (result !== false) setInputValue('')
    } catch {
      // Caller already surfaced the error; keep the text so they can retry.
    } finally {
      setBusy(false)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    submit(active >= 0 ? suggestions[active] : inputValue)
  }

  const handleInputChange = (value: string) => {
    setInputValue(value)
    setNotice(null)
    setActive(-1)
    setSuggestions(matchColleges(allColleges.current, normalize(value)))
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' && suggestions.length) {
      e.preventDefault()
      setActive((a) => (a + 1) % suggestions.length)
    } else if (e.key === 'ArrowUp' && suggestions.length) {
      e.preventDefault()
      setActive((a) => (a <= 0 ? suggestions.length - 1 : a - 1))
    } else if (e.key === 'Escape' && suggestions.length) {
      e.preventDefault()
      closeList()
    }
  }

  const handleSuggestionClick = (s: string) => {
    setInputValue(s)
    closeList()
    inputRef.current?.focus()
  }

  const open = suggestions.length > 0
  const query = normalize(inputValue)

  return (
    <form className={`guess-form${shaking ? ' shake' : ''}`} onSubmit={handleSubmit}>
      <div className="guess-input-wrapper">
        <input
          ref={inputRef}
          type="text"
          value={inputValue}
          onChange={(e) => handleInputChange(e.target.value)}
          onKeyDown={handleKeyDown}
          onBlur={closeList}
          // No "name" in the placeholder/name: iOS Safari reads it as a
          // contact field and shows "AutoFill Contact" despite autoComplete.
          placeholder="Type a college…"
          name="college-guess"
          className="guess-input"
          disabled={isDisabled}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          enterKeyHint="go"
          aria-label="College guess"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={listId}
          aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
          aria-describedby={notice ? noticeId : undefined}
        />
        <ul className="suggestions-list" role="listbox" id={listId} hidden={!open}>
          {suggestions.map((s, i) => (
            <li
              key={s}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={`suggestion-item${i === active ? ' active' : ''}`}
              onMouseDown={(e) => e.preventDefault()} /* prevent input blur */
              onClick={() => handleSuggestionClick(s)}
            >
              {/* One child: on touch screens the row is a flex box, which
                  would split the <mark> and the rest into separate items and
                  make the accessible name "Gonz aga". */}
              <span>{highlight(s, query)}</span>
            </li>
          ))}
        </ul>
      </div>
      <button type="submit" className="guess-button" disabled={isDisabled}>
        {busy ? <span className="spinner" aria-label="Checking" /> : submitLabel}
      </button>
      {extraAction}
      {notice && (
        <p className="input-notice" id={noticeId} role="status">
          {notice}
        </p>
      )}
    </form>
  )
}

export default CollegeInput
