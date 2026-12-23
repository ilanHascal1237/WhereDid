import React, { useEffect, useRef, useState } from 'react'
import { GuessOutcome, Player } from '../types'
import { buildShareText } from '../services/stats'
import Countdown from './Countdown'
import HowEveryoneDid from './HowEveryoneDid'
import type { Distribution } from '../services/communityStats'
import './ResultTicket.css'

export interface TicketStats {
  streak: number
  best: number
  won: number
  played: number
}

interface ResultTicketProps {
  won: boolean
  player: Player | null
  // One entry per guess made, in order.
  trail: GuessOutcome[]
  maxGuesses: number
  date: string | null
  // Hints revealed / available this round. Shown as a note, never a penalty.
  hintsUsed?: number
  hintsTotal?: number
  stats: TicketStats
  // How today's Daily players did; the block is left out when null.
  distribution?: Distribution | null
  onNewPuzzle?: () => void
  // Next Daily reset from the API (ISO instant) and its time zone
  resetAt?: string
  timeZone?: string
  // Extra content under the answer (e.g. a "did you know" line later).
  extra?: React.ReactNode
  actions?: React.ReactNode
  // Move focus (and scroll) to the ticket when it appears mid-session, so
  // keyboard and screen-reader users land on the result.
  focusOnMount?: boolean
}

const TRAIL_LABEL: Record<GuessOutcome, string> = {
  correct: 'correct',
  close: 'close',
  wrong: 'wrong',
}

/**
 * End-of-game "ticket stub" for Daily (design board option A): stamp,
 * answer and player on top; tear line; guess trail, how today went, the
 * player's own record, copy-result and countdown below.
 */
const ResultTicket: React.FC<ResultTicketProps> = ({
  won,
  player,
  trail,
  maxGuesses,
  date,
  hintsUsed = 0,
  hintsTotal = 0,
  stats,
  distribution = null,
  onNewPuzzle,
  resetAt,
  timeZone,
  extra,
  actions,
  focusOnMount = false,
}) => {
  const ticketRef = useRef<HTMLElement>(null)
  const [toast, setToast] = useState('')
  const [fallbackText, setFallbackText] = useState<string | null>(null)
  const fallbackRef = useRef<HTMLTextAreaElement>(null)

  const shareText = buildShareText({
    date,
    trail,
    maxGuesses,
    won,
    streak: stats.streak,
    hintsUsed,
    // The address the player is on, so the link follows a custom domain.
    url: window.location.origin,
  })

  useEffect(() => {
    if (focusOnMount) ticketRef.current?.focus()
  }, [focusOnMount])

  useEffect(() => {
    if (!toast) return
    const id = window.setTimeout(() => setToast(''), 2500)
    return () => window.clearTimeout(id)
  }, [toast])

  useEffect(() => {
    if (fallbackText) fallbackRef.current?.select()
  }, [fallbackText])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(shareText)
      setFallbackText(null)
      setToast('Copied. Paste it anywhere.')
    } catch {
      setFallbackText(shareText)
      setToast("Couldn't copy automatically. The text is selected below, so copy it yourself.")
    }
  }

  const used = trail.length
  const stamp = won ? `Solved in ${used}` : 'Out of guesses'
  const subParts = [
    player?.name,
    player?.team,
    player?.classYear ? `Class of ${player.classYear}` : null,
  ].filter(Boolean)
  const trailSummary = Array.from({ length: maxGuesses }, (_, i) =>
    i < used ? TRAIL_LABEL[trail[i]] : 'unused'
  ).join(', ')

  const trailNote = [
    `${used} ${used === 1 ? 'guess' : 'guesses'}`,
    hintsTotal > 0 && (hintsUsed > 0 ? `${hintsUsed} ${hintsUsed === 1 ? 'hint' : 'hints'}` : 'no hints'),
  ]
    .filter(Boolean)
    .join(', ')

  return (
    <article
      ref={ticketRef}
      tabIndex={-1}
      className={`result-ticket ${won ? 'won' : 'lost'}`}
      aria-labelledby="result-answer"
    >
      <div className="ticket-top">
        <span
          className="stamp"
          aria-label={won ? `Solved in ${used} guess${used === 1 ? '' : 'es'}` : 'Out of guesses'}
        >
          {stamp}
        </span>
        {player?.collegeLogo && <img className="ticket-logo" src={player.collegeLogo} alt="" />}
        <h2 className="answer" id="result-answer">
          {player?.college || 'Unknown'}
        </h2>
        {subParts.length > 0 && <p className="answer-sub">{subParts.join(' · ')}</p>}
        {extra}
      </div>

      <div className="perf" aria-hidden="true" />

      <div className="ticket-bottom">
        <div className="trail-row">
          <div className="trail" role="img" aria-label={`Your guesses: ${trailSummary}`}>
            {Array.from({ length: maxGuesses }, (_, i) => (
              <i key={i} className={i < used ? trail[i] : 'empty'} />
            ))}
          </div>
          <p className="trail-note">{trailNote}</p>
        </div>

        {distribution && (
          <HowEveryoneDid dist={distribution} won={won} guesses={used} maxGuesses={maxGuesses} />
        )}

        <section className="record" aria-labelledby="record-title">
          <h3 className="record-title" id="record-title">
            Your record
          </h3>
          <dl className="record-stats">
            <div>
              <dt>Streak</dt>
              <dd>{stats.streak}</dd>
            </div>
            <div>
              <dt>Best streak</dt>
              <dd>{stats.best}</dd>
            </div>
            <div>
              <dt>Solved</dt>
              <dd>
                {stats.won} of {stats.played}
              </dd>
            </div>
          </dl>
        </section>

        <button type="button" className="copy-button" onClick={copy}>
          Copy result
        </button>
        <p className="toast" role="status" aria-live="polite">
          {toast}
        </p>
        {fallbackText && (
          <textarea
            ref={fallbackRef}
            className="share-fallback"
            readOnly
            value={fallbackText}
            rows={3}
            aria-label="Result text to copy"
          />
        )}
        {actions && <div className="ticket-actions">{actions}</div>}

        <Countdown
          label="Next player in"
          resetAt={resetAt}
          timeZone={timeZone}
          onComplete={onNewPuzzle}
        />
      </div>
    </article>
  )
}

export default ResultTicket
