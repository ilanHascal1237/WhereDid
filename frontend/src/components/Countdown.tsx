import React, { useEffect, useRef, useState } from 'react'
import { describeDuration, formatHMS, secondsUntilReset } from '../services/time'

interface CountdownProps {
  label: string
  // Server's next-reset instant (ISO); without it, midnight in timeZone.
  resetAt?: string
  timeZone?: string
  // Called once when the countdown reaches zero (new puzzle available).
  onComplete?: () => void
}

/**
 * Ticking HH:MM:SS countdown to the next Daily. The visible digits are
 * hidden from screen readers, which get a coarse "N hours, M minutes"
 * label instead of a per-second announcement.
 */
const Countdown: React.FC<CountdownProps> = ({ label, resetAt, timeZone, onComplete }) => {
  const [seconds, setSeconds] = useState(() => secondsUntilReset(resetAt, timeZone))

  useEffect(() => {
    const tick = () => setSeconds(secondsUntilReset(resetAt, timeZone))
    tick()
    const id = window.setInterval(tick, 1000)
    return () => window.clearInterval(id)
  }, [resetAt, timeZone])

  // With resetAt, completion is reaching zero (once per resetAt; the page
  // retries if the server hasn't rolled over yet). Without it, midnight
  // wraps the value back to ~86400, so treat that jump as completion.
  const prev = useRef(seconds)
  const completedFor = useRef<string | null>(null)
  useEffect(() => {
    if (resetAt) {
      if (seconds === 0 && completedFor.current !== resetAt) {
        completedFor.current = resetAt
        onComplete?.()
      }
    } else if (seconds > prev.current + 60) {
      onComplete?.()
    }
    prev.current = seconds
  }, [seconds, resetAt, onComplete])

  return (
    <div className="countdown">
      <span>{label}</span>
      <b role="timer" aria-label={`${label} ${describeDuration(seconds)}`}>
        <span aria-hidden="true">{formatHMS(seconds)}</span>
      </b>
    </div>
  )
}

export default Countdown
