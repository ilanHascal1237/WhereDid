import { forwardRef } from 'react'

interface HintListProps {
  hints: string[]
  // How many hints are unlocked, in order. Defaults to all.
  revealed?: number
  highlightNewest?: boolean
  // Show still-locked hints as dashed placeholder rungs (with
  // `lockedLabel`), or leave them out entirely.
  showLocked?: boolean
  lockedLabel?: string
}

/**
 * The hint ladder: numbered college hints (colors, conference, mascot).
 * The ref points at the newest revealed rung, so callers can move focus to
 * it.
 */
const HintList = forwardRef<HTMLLIElement, HintListProps>(function HintList(
  {
    hints,
    revealed = hints.length,
    highlightNewest = false,
    showLocked = true,
    lockedLabel = 'Locked',
  },
  newestRef
) {
  const visible = showLocked ? hints : hints.slice(0, revealed)
  if (visible.length === 0) return null
  return (
    <ol className="hint-ladder">
      {visible.map((hint, index) => {
        const locked = index >= revealed
        const newest = index === revealed - 1
        const fresh = highlightNewest && newest
        return (
          <li
            key={index}
            ref={newest ? newestRef : undefined}
            tabIndex={newest ? -1 : undefined}
            className={`rung${locked ? ' locked' : ''}${fresh ? ' fresh' : ''}`}
          >
            <span className="rung-number" aria-hidden="true">
              {String(index + 1).padStart(2, '0')}
            </span>
            <span>{locked ? lockedLabel : hint}</span>
          </li>
        )
      })}
    </ol>
  )
})

export default HintList
