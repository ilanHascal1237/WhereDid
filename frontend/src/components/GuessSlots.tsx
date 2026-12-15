import React from 'react'

interface GuessSlotsProps {
  max: number
  used: number
  won: boolean
}

/**
 * Compact row of pips, one per allowed guess (wrong, correct or empty),
 * with the "guesses left" count. Kept small so the input stays high on
 * phones.
 */
const GuessSlots: React.FC<GuessSlotsProps> = ({ max, used, won }) => {
  const left = max - used
  return (
    <div className="guess-slots">
      <div className="slots" aria-hidden="true">
        {Array.from({ length: max }, (_, i) => {
          const state = i >= used ? 'empty' : won && i === used - 1 ? 'correct' : 'wrong'
          return <span key={i} className={`slot ${state}`} />
        })}
      </div>
      <p className="guesses-left" aria-live="polite">
        {won ? `Solved in ${used}` : `${left} guess${left === 1 ? '' : 'es'} left`}
      </p>
    </div>
  )
}

export default GuessSlots
