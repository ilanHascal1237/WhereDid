import React, { useEffect, useId, useRef, useState } from 'react'
import HintList from './HintList'

interface HintRevealProps {
  hints: string[]
  // How many are shown. Owned by the caller (persisted for Daily, reset per
  // round for Endless).
  revealed: number
  onReveal: () => void
  // False once the round is over: what's revealed stays, no more reveals.
  canReveal?: boolean
}

/**
 * Hints hidden until the player asks. Each press of "Show hint" reveals one
 * more, in the API's vague-to-specific order, until all are out; then the
 * button goes away. The newest hint is announced in a live region, and if
 * the button disappears focus moves to that hint so it isn't lost.
 */
const HintReveal: React.FC<HintRevealProps> = ({ hints, revealed, onReveal, canReveal = true }) => {
  const titleId = useId()
  const newestRef = useRef<HTMLLIElement>(null)
  const [announcement, setAnnouncement] = useState('')
  // Only react to reveals made here, not to a restored count on load.
  const revealedByUser = useRef(false)
  const total = hints.length
  const remaining = total - revealed

  useEffect(() => {
    if (!revealedByUser.current || revealed === 0) return
    revealedByUser.current = false
    setAnnouncement(`Hint ${revealed} of ${total}: ${hints[revealed - 1]}`)
    if (revealed >= total) newestRef.current?.focus()
  }, [revealed, total, hints])

  if (total === 0) return null

  const handleClick = () => {
    revealedByUser.current = true
    onReveal()
  }

  const showButton = canReveal && remaining > 0
  const label = revealed === 0 ? 'Show hint' : 'Show next hint'

  return (
    <section className="hints-section" aria-labelledby={titleId}>
      <div className="hints-header">
        <h2 id={titleId}>Hints</h2>
        <span className="hint-count">
          {revealed}/{total} shown
        </span>
      </div>
      <HintList
        ref={newestRef}
        hints={hints}
        revealed={revealed}
        showLocked={false}
        highlightNewest={revealed > 0}
      />
      {showButton && (
        <button
          type="button"
          className="reveal-hint-button"
          onClick={handleClick}
          // Same words as the visible text, so voice control ("click Show
          // next hint") matches it (WCAG 2.5.3).
          aria-label={`${label}, ${remaining} available`}
        >
          <span className="reveal-hint-label">{label}</span>{' '}
          <span className="reveal-hint-count" aria-hidden="true">
            {remaining} available
          </span>
        </button>
      )}
      {!canReveal && revealed === 0 && <p className="hint-none">No hints used.</p>}
      <p className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </p>
    </section>
  )
}

export default HintReveal
