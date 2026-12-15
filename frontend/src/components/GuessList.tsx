import React from 'react'

export type GuessState = 'correct' | 'close' | 'wrong'

export interface GuessEntry {
  text: string
  state: GuessState
  // Optional right-aligned detail, e.g. "Big East · right conference" once
  // the API can say how close a miss was.
  note?: string
}

interface GuessListProps {
  guesses: GuessEntry[]
  label?: string
}

const STATE_LABEL: Record<GuessState, string> = {
  correct: 'Correct',
  close: 'Close',
  wrong: 'Wrong',
}

/**
 * Previous guesses as filled rows. Color carries the result, and each row
 * also says it in text so it doesn't rely on color alone.
 */
const GuessList: React.FC<GuessListProps> = ({ guesses, label = 'Your guesses' }) => {
  if (guesses.length === 0) return null
  return (
    <section className="guesses-section" aria-label={label}>
      <ol className="guess-rows">
        {guesses.map((g, i) => (
          <li key={i} className={`guess-row ${g.state}`}>
            <span className="guess-text">{g.text}</span>
            <small>{g.note ?? STATE_LABEL[g.state]}</small>
          </li>
        ))}
      </ol>
    </section>
  )
}

export default GuessList
