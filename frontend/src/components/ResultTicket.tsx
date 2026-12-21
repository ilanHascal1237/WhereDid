import React, { useEffect, useRef, useState } from 'react'
import { Difficulty, GuessOutcome, Player } from '../types'
import { buildShareText } from '../services/stats'
import Countdown from './Countdown'
import HowEveryoneDid from './HowEveryoneDid'
import type { Distribution } from '../services/communityStats'
import './ResultTicket.css'

export interface TicketStats {
  streak: number
  played: number
  winRate: number
}

interface ResultTicketProps {
  won: boolean
  player: Player | null
  // One entry per guess made, in order.
  trail: GuessOutcome[]
  maxGuesses: number
  difficulty: Difficulty
  date: string | null
  // Hints revealed / available this round. Shown as a note, never a penalty.
  hintsUsed?: number
  hintsTotal?: number
  stats: TicketStats
  // "1,204 players today · 62% solved"; left out when null.
  community?: string | null
  // How today's players did at this difficulty; the block is left out when null.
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
 * answer and player on top; tear line; guess trail, stats, countdown and
 * copy-result below.
 */
const ResultTicket: React.FC<ResultTicketProps> = ({
  won,
  player,
  trail,
  maxGuesses,
  difficulty,
  date,
  hintsUsed = 0,
  hintsTotal = 0,
  stats,
  community = null,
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
    difficulty,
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
        <div className="trail" role="img" aria-label={`Your guesses: ${trailSummary}`}>
          {Array.from({ length: maxGuesses }, (_, i) => (
            <i key={i} className={i < used ? trail[i] : 'empty'} />
          ))}
        </div>
        {hintsTotal > 0 && (
          <p className="hints-used">
            Hints used: {hintsUsed}/{hintsTotal}
          </p>
        )}

        <dl className="mini-stats">
          <div>
            <dt>Streak</dt>
            <dd>{stats.streak}</dd>
          </div>
          <div>
            <dt>Played</dt>
            <dd>{stats.played}</dd>
          </div>
          <div>
            <dt>Won</dt>
            <dd>{stats.winRate}%</dd>
          </div>
        </dl>
        {community && <p className="community-line">{community}</p>}
        {distribution && (
          <HowEveryoneDid dist={distribution} difficulty={difficulty} won={won} guesses={used} />
        )}

        <Countdown
          label="Next player in"
          resetAt={resetAt}
          timeZone={timeZone}
          onComplete={onNewPuzzle}
        />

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
      </div>
    </article>
  )
}

export default ResultTicket
