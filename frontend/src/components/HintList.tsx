import React from 'react'

interface HintListProps {
  hints: string[]
  // How many hints are unlocked. Defaults to all. Built so progressive hints
  // (one more per wrong guess) only need to pass a number: locked hints show
  // as dashed placeholder rungs, and the newest unlocked one is highlighted.
  revealed?: number
  highlightNewest?: boolean
}

/**
 * The hint ladder: numbered college hints (colors, conference, mascot).
 */
const HintList: React.FC<HintListProps> = ({
  hints,
  revealed = hints.length,
  highlightNewest = false,
}) => (
  <ol className="hint-ladder">
    {hints.map((hint, index) => {
      const locked = index >= revealed
      const fresh = highlightNewest && index === revealed - 1
      return (
        <li key={index} className={`rung${locked ? ' locked' : ''}${fresh ? ' fresh' : ''}`}>
          <span className="rung-number" aria-hidden="true">
            {String(index + 1).padStart(2, '0')}
          </span>
          <span>{locked ? 'Unlocks after your next guess' : hint}</span>
        </li>
      )
    })}
  </ol>
)

export default HintList
