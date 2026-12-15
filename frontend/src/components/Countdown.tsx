import React, { useEffect, useRef, useState } from 'react'
import { describeDuration, formatHMS, secondsToMidnightET } from '../services/time'

interface CountdownProps {
  label: string
  // Called once when the countdown reaches zero (new puzzle available).
  onComplete?: () => void
}

/**
 * Ticking HH:MM:SS countdown to the next Daily (midnight US Eastern). The
 * visible digits are hidden from screen readers, which get a coarse
 * "N hours, M minutes" label instead of a per-second announcement.
 */
const Countdown: React.FC<CountdownProps> = ({ label, onComplete }) => {
  const [seconds, setSeconds] = useState(() => secondsToMidnightET())

  useEffect(() => {
    const id = window.setInterval(() => setSeconds(secondsToMidnightET()), 1000)
    return () => window.clearInterval(id)
  }, [])

  // Midnight wraps the value back to ~86400; treat that jump as completion.
  const prev = useRef(seconds)
  useEffect(() => {
    if (seconds > prev.current + 60) onComplete?.()
    prev.current = seconds
  }, [seconds, onComplete])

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
