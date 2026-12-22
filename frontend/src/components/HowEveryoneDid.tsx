import React from 'react'
import { Distribution, distributionRows, formatStanding } from '../services/communityStats'

interface HowEveryoneDidProps {
  dist: Distribution
  won: boolean
  // Guesses this player used, and the most the board allowed.
  guesses: number
  maxGuesses: number
}

/**
 * "Better than 64% of 612 players today", then one bar per guess count
 * plus Missed, as a share of everyone who finished today's Daily.
 * This player's bar is the accent color and says "You". Only shown on the
 * result ticket, so it can't hint at the day before the player has played.
 */
const HowEveryoneDid: React.FC<HowEveryoneDidProps> = ({ dist, won, guesses, maxGuesses }) => {
  const standing = formatStanding(dist, won, guesses)
  const rows = distributionRows(dist, won, guesses, maxGuesses)
  // The longest bar fills the track, so small days still read at a glance;
  // the percent beside each bar carries the actual share.
  const longest = Math.max(1, ...rows.map((r) => r.percent))
  return (
    <section className="everyone" aria-labelledby="everyone-title">
      {standing && <p className="everyone-standing">{standing}</p>}
      <h3 className="everyone-title" id="everyone-title">
        How everyone did today{' '}
        <span className="everyone-count">
          {dist.finished.toLocaleString('en-US')} {dist.finished === 1 ? 'result' : 'results'}
        </span>
      </h3>
      <ol className="everyone-dist">
        {rows.map((row) => (
          <li key={row.label} className={row.isYou ? 'you' : undefined}>
            <span className="visually-hidden">{row.description}</span>
            <span className="everyone-label" aria-hidden="true">
              {row.label}
            </span>
            <span className="everyone-track" aria-hidden="true">
              <span className="everyone-bar" style={{ width: `${(row.percent / longest) * 100}%` }} />
            </span>
            <span className="everyone-value" aria-hidden="true">
              {row.percent}%{row.isYou && <b className="everyone-you"> You</b>}
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}

export default HowEveryoneDid
