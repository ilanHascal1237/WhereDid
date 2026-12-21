import React, { useEffect, useRef, useState } from 'react'
import OptionPicker, { Option } from './OptionPicker'
import { CloseIcon } from './icons'
import {
  dailyStatsAsOf,
  bestScoreKey,
  loadBestScore,
  loadStreak,
  formatShortDate,
} from '../services/stats'
import { cachedServerToday, fetchServerToday } from '../services/serverDate'
import { gameService } from '../services/gameService'
import { Standing, standingNotes } from '../services/standing'
import { ThemePreference } from '../services/theme'
import { Difficulty, League } from '../types'
import './InfoDialog.css'

export type InfoTab = 'help' | 'stats'

interface InfoDialogProps {
  open: boolean
  tab: InfoTab
  onTabChange: (tab: InfoTab) => void
  onClose: () => void
  theme: ThemePreference
  onThemeChange: (theme: ThemePreference) => void
}

const TAB_OPTIONS: Option<InfoTab>[] = [
  { value: 'help', label: 'How to play' },
  { value: 'stats', label: 'Stats' },
]

const THEME_OPTIONS: Option<ThemePreference>[] = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
]

const DIFFICULTIES: Difficulty[] = ['easy', 'medium', 'hard']
const LEAGUES: { value: League; label: string }[] = [
  { value: 'all', label: 'NBA + NFL' },
  { value: 'NBA', label: 'NBA' },
  { value: 'NFL', label: 'NFL' },
]

const HowToPlay: React.FC = () => (
  <div className="info-body">
    <p>Name the college an NBA or NFL player went to. Type a school and pick it from the list.</p>
    <h3>Daily</h3>
    <p>
      One mystery player a day, the same for everyone. A win adds to your streak. A new player
      arrives at midnight US Eastern.
    </p>
    <p>
      Hints are hidden until you want one. Tap <strong>Show hint</strong> to reveal the next
      clue about the college: its colors, then its conference, then its mascot. Hints don't cost
      anything, but your result shows how many you used.
    </p>
    <table className="info-table">
      <caption className="visually-hidden">Daily difficulty</caption>
      <thead>
        <tr>
          <th scope="col">Difficulty</th>
          <th scope="col">Hints available</th>
          <th scope="col">Guesses</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">Easy</th>
          <td>3</td>
          <td>6</td>
        </tr>
        <tr>
          <th scope="row">Medium</th>
          <td>2</td>
          <td>4</td>
        </tr>
        <tr>
          <th scope="row">Hard</th>
          <td>1</td>
          <td>3</td>
        </tr>
      </tbody>
    </table>
    <h3>Endless</h3>
    <p>
      As many players as you can, one guess each. A miss or a skip costs one of 3 lives. Hints
      work like Daily: hidden until you ask, and they reset for each player.
    </p>
    <h3>Mascot</h3>
    <p>
      Name the school behind a mascot. The clues shown with it are part of the question, so
      they're always visible. Plenty of schools share a mascot, so any school that fits every clue
      counts.
    </p>
    <h3>Tips</h3>
    <ul>
      <li>"University of Michigan", "Michigan" and "MICH" all count.</li>
      <li>Use the arrow keys and Enter to pick a suggestion.</li>
      <li>Progress and stats are saved in this browser only.</li>
    </ul>
  </div>
)

/**
 * "Top 15%" under a stat, as a second <dd> for the same term, so the value's
 * own <dd> stays just the number. Read as "Top 15% of today's players".
 */
const StandingNote: React.FC<{ text: string | null }> = ({ text }) =>
  text ? (
    <dd className="stat-standing">
      {text}
      <span className="visually-hidden"> of today's players</span>
    </dd>
  ) : null

const Stats: React.FC = () => {
  // The streak is judged as of the server's today, which Endless and Mascot
  // don't load, so it's asked for here (remembered for the day). Until it
  // answers, or if it can't, storage's newest Daily date stands in.
  const [serverToday, setServerToday] = useState<string | null>(() => cachedServerToday())
  // While the date is being asked for, the streak shows a placeholder rather
  // than the storage guess, which could flip (say 3 to 0) when it answers.
  // Without a won day there's no streak to judge, so nothing is asked.
  const [checking, setChecking] = useState(() => !serverToday && !!loadStreak().lastWonDate)
  useEffect(() => {
    if (serverToday || !loadStreak().lastWonDate) return
    let live = true
    fetchServerToday().then((date) => {
      if (!live) return
      if (date) setServerToday(date)
      setChecking(false)
    })
    return () => {
      live = false
    }
  }, [serverToday])
  const daily = dailyStatsAsOf(serverToday)
  const current = daily.current
  const maxDist = Math.max(1, ...daily.distribution)

  // How today's players' streaks and win rates spread ("Top 15%"). Only
  // asked for once there's a Daily on record; the notes show only if this
  // browser finished the day the server answers for. Nothing waits on it,
  // and a failure just leaves the notes out.
  const [standing, setStanding] = useState<Standing | null>(null)
  const hasPlayed = daily.played > 0
  useEffect(() => {
    if (!hasPlayed) return
    let live = true
    gameService
      .getDailyStanding()
      .then((s) => {
        if (live) setStanding(s)
      })
      .catch(() => {})
    return () => {
      live = false
    }
  }, [hasPlayed])
  const finishedThatDay = !!standing && daily.recent.some((r) => r.date === standing.date)
  const notes = standingNotes(daily, standing, finishedThatDay)
  const anyNote = !!(notes.winRate || notes.best || (notes.current && !checking))

  return (
    <div className="info-body">
      <h3>Daily</h3>
      {daily.played === 0 ? (
        <p className="info-empty">No Daily games yet. Today's player is waiting.</p>
      ) : (
        <>
          <dl className="stat-grid">
            <div>
              <dt>Played</dt>
              <dd>{daily.played}</dd>
            </div>
            <div>
              <dt>Won</dt>
              <dd>{daily.winRate}%</dd>
              <StandingNote text={notes.winRate} />
            </div>
            <div>
              <dt>Streak</dt>
              <dd aria-busy={checking || undefined}>
                {checking ? <span aria-label="Checking today's date">…</span> : current}
              </dd>
              {!checking && <StandingNote text={notes.current} />}
            </div>
            <div>
              <dt>Best streak</dt>
              <dd>{daily.best}</dd>
              <StandingNote text={notes.best} />
            </div>
          </dl>
          {anyNote && (
            <p className="stat-standing-help">
              Top % compares you with today's Daily players, using the streaks and win rates their
              browsers report.
            </p>
          )}
          <h4>Wins by guesses</h4>
          <ol className="dist">
            {daily.distribution.map((n, i) => (
              <li key={i} title={`${n} win${n === 1 ? '' : 's'} in ${i + 1}`}>
                <span className="visually-hidden">
                  {n} win{n === 1 ? '' : 's'} in {i + 1} guess{i === 0 ? '' : 'es'}
                </span>
                <span className="dist-label" aria-hidden="true">
                  {i + 1}
                </span>
                <span className="dist-track" aria-hidden="true">
                  <span className="dist-bar" style={{ width: `${(n / maxDist) * 100}%` }} />
                </span>
                <span className="dist-value" aria-hidden="true">
                  {n}
                </span>
              </li>
            ))}
          </ol>
          <h4>Recent days</h4>
          <ol className="recent-days">
            {daily.recent.map((r) => (
              <li
                key={r.date}
                className={r.status}
                title={`${formatShortDate(r.date)}: ${r.status === 'won' ? `won in ${r.guesses}` : 'lost'}`}
              >
                <span aria-hidden="true">{r.status === 'won' ? r.guesses : 'X'}</span>
                <span className="visually-hidden">
                  {formatShortDate(r.date)}, {r.status === 'won' ? `won in ${r.guesses}` : 'lost'}
                </span>
              </li>
            ))}
          </ol>
        </>
      )}

      <h3>Best scores</h3>
      <table className="info-table">
        <caption className="visually-hidden">Best Endless and Mascot scores</caption>
        <thead>
          <tr>
            <th scope="col">Mode</th>
            <th scope="col">Easy</th>
            <th scope="col">Medium</th>
            <th scope="col">Hard</th>
          </tr>
        </thead>
        <tbody>
          {LEAGUES.map((l) => (
            <tr key={l.value}>
              <th scope="row">Endless · {l.label}</th>
              {DIFFICULTIES.map((d) => (
                <td key={d}>{loadBestScore(bestScoreKey.endless(l.value, d)) || '–'}</td>
              ))}
            </tr>
          ))}
          <tr>
            <th scope="row">Mascot</th>
            {DIFFICULTIES.map((d) => (
              <td key={d}>{loadBestScore(bestScoreKey.mascot(d)) || '–'}</td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  )
}

/**
 * How to play, stats and settings in one modal. Uses the native <dialog>
 * element, which gives focus trapping, Escape to close and inert background
 * for free.
 */
const InfoDialog: React.FC<InfoDialogProps> = ({
  open,
  tab,
  onTabChange,
  onClose,
  theme,
  onThemeChange,
}) => {
  const ref = useRef<HTMLDialogElement>(null)
  // Re-read stats every time the dialog opens.
  const [openCount, setOpenCount] = useState(0)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) {
      setOpenCount((n) => n + 1)
      if (typeof dialog.showModal === 'function') dialog.showModal()
      else dialog.setAttribute('open', '')
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [open])

  return (
    <dialog
      ref={ref}
      className="info-dialog"
      aria-labelledby="info-dialog-title"
      onClose={onClose}
      onClick={(e) => {
        // Click on the backdrop (the dialog element itself) closes it.
        if (e.target === ref.current) onClose()
      }}
    >
      <div className="info-inner">
        <header className="info-header">
          <h2 id="info-dialog-title">{tab === 'help' ? 'How to play' : 'Your stats'}</h2>
          <button type="button" className="info-close" onClick={onClose} aria-label="Close">
            <CloseIcon />
          </button>
        </header>
        <OptionPicker label="Section" options={TAB_OPTIONS} value={tab} onChange={onTabChange} />
        {tab === 'help' ? <HowToPlay /> : <Stats key={openCount} />}
        <footer className="info-footer">
          <span>Theme</span>
          <OptionPicker label="Theme" options={THEME_OPTIONS} value={theme} onChange={onThemeChange} />
        </footer>
      </div>
    </dialog>
  )
}

export default InfoDialog
