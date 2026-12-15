import React, { useState } from 'react'
import { Analytics, Mode, adminGet } from './adminApi'
import type { TabProps } from './AdminPage'
import { BarChart, HBarList, LineChart, MODE_COLORS } from './charts'
import { fmtNum, fmtPct, usePolling } from './hooks'

const RANGES = [7, 30, 90]
const MODES: Mode[] = ['daily', 'endless', 'mascot']
const MODE_LABEL: Record<Mode, string> = { daily: 'Daily', endless: 'Endless', mascot: 'Mascot' }

const shortDate = (iso: string) => iso.slice(5) // MM-DD

// One bar per score, or ranges of scores once there would be more than 40 bars
const scoreBins = (buckets: { score: number; n: number }[], max: number) => {
  const width = Math.max(1, Math.ceil((max + 1) / 40))
  const bins = Array.from({ length: Math.floor(max / width) + 1 }, (_, i) => ({
    label: width === 1 ? String(i) : `${i * width}-${i * width + width - 1}`,
    value: 0,
  }))
  buckets.forEach((b) => {
    bins[Math.floor(b.score / width)].value += b.n
  })
  return bins
}

const GamesTab: React.FC<TabProps> = ({ token, onAuthError }) => {
  const [range, setRange] = useState(30)
  const [wrongMode, setWrongMode] = useState<'all' | Mode>('all')
  const [scoreMode, setScoreMode] = useState<'endless' | 'mascot'>('endless')
  const [showTable, setShowTable] = useState(false)

  const { data, error, loading } = usePolling(
    // the server picks "today" (its game time zone), so ask for N days back from it
    () => adminGet<Analytics>('/analytics', token, { days: range }),
    [token, range],
    null,
    onAuthError
  )

  const controls = (
    <div className="admin-toolbar">
      <div className="admin-seg" role="group" aria-label="Date range">
        {RANGES.map((r) => (
          <button key={r} className={range === r ? 'active' : ''} onClick={() => setRange(r)}>
            {r} days
          </button>
        ))}
      </div>
    </div>
  )

  if (loading && !data) return <>{controls}<p className="admin-empty">Loading analytics…</p></>
  if (error && !data) return <>{controls}<p className="admin-error">{error}</p></>
  const a = data as Analytics
  const labels = a.days.map((d) => shortDate(d.date))
  const dist = Object.entries(a.guess_distribution)
  const distTotal = dist.reduce((s, [, n]) => s + n, 0)
  const scores = a.scores[scoreMode]

  return (
    <div className="admin-stack">
      {controls}
      <section className="admin-card">
        <div className="admin-stats">
          <div className="admin-stat">
            <span className="admin-stat-label">Daily games finished</span>
            <span className="admin-stat-value">{fmtNum(a.totals.daily_finishes)}</span>
            <span className="admin-stat-note">{fmtPct(a.totals.daily_win_rate)} won</span>
          </div>
          {MODES.slice(1).map((m) => (
            <div className="admin-stat" key={m}>
              <span className="admin-stat-label">{MODE_LABEL[m]} runs</span>
              <span className="admin-stat-value">{fmtNum(a.totals.plays[m])}</span>
              <span className="admin-stat-note">avg score {a.scores[m as 'endless' | 'mascot'].mean ?? '—'}</span>
            </div>
          ))}
          <div className="admin-stat">
            <span className="admin-stat-label">Guesses recorded</span>
            <span className="admin-stat-value">{fmtNum(a.totals.guesses)}</span>
          </div>
        </div>
      </section>

      <section className="admin-card admin-grid-2">
        <div>
          <h3>Daily active players</h3>
          <LineChart
            label="Daily active players per day"
            labels={labels}
            series={[{ name: 'All modes', color: 'var(--gold)', values: a.days.map((d) => d.active) }]}
          />
        </div>
        <div>
          <h3>Games per day, by mode</h3>
          <LineChart
            label="Finished games per day by mode"
            labels={labels}
            series={MODES.map((m) => ({ name: MODE_LABEL[m], color: MODE_COLORS[m], values: a.days.map((d) => d.plays[m]) }))}
          />
        </div>
        <div>
          <h3>Daily win rate</h3>
          <LineChart
            label="Daily challenge win rate per day"
            labels={labels}
            yMax={1}
            format={(v) => fmtPct(v, 0)}
            series={[{ name: 'Win rate', color: 'var(--gold)', values: a.days.map((d) => d.win_rate) }]}
          />
        </div>
        <div>
          <h3>Guess distribution (daily)</h3>
          <HBarList
            empty="No finished dailies in this range"
            rows={dist.map(([k, n]) => ({
              label: k === 'X' ? 'Lost' : `${k} ${k === '1' ? 'guess' : 'guesses'}`,
              value: n,
              note: distTotal ? fmtPct(n / distTotal, 0) : undefined,
              color: k === 'X' ? 'var(--brick)' : undefined,
            }))}
          />
        </div>
      </section>

      <section className="admin-card">
        <h3>Hardest dailies (lowest win rate)</h3>
        {a.hardest_dailies.length === 0 ? (
          <p className="admin-empty">Not enough plays yet (needs 3+ finishes per day).</p>
        ) : (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Player</th>
                  <th className="num">Win rate</th>
                  <th className="num">Plays</th>
                  <th>Top wrong guesses</th>
                </tr>
              </thead>
              <tbody>
                {a.hardest_dailies.map((h) => (
                  <tr key={h.date}>
                    <td>{h.date}</td>
                    <td>
                      {h.player ? (
                        <>
                          {h.player.name} <small>({h.player.league}, {h.player.college}{h.player.tier ? `, ${h.player.tier}` : ''})</small>
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="num">{fmtPct(h.win_rate, 0)}</td>
                    <td className="num">{h.plays}</td>
                    <td>{h.top_wrong.map((w) => `${w.guess} (${w.n})`).join(', ') || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="admin-card admin-grid-2">
        <div>
          <div className="admin-card-head">
            <h3>Most common wrong guesses</h3>
            <div className="admin-seg admin-seg-sm" role="group" aria-label="Mode">
              {(['all', ...MODES] as const).map((m) => (
                <button key={m} className={wrongMode === m ? 'active' : ''} onClick={() => setWrongMode(m)}>
                  {m === 'all' ? 'All' : MODE_LABEL[m]}
                </button>
              ))}
            </div>
          </div>
          <HBarList rows={a.wrong_guesses[wrongMode].slice(0, 10).map((g) => ({ label: g.guess, value: g.n }))} />
        </div>
        <div>
          <div className="admin-card-head">
            <h3>Score distribution</h3>
            <div className="admin-seg admin-seg-sm" role="group" aria-label="Mode">
              {(['endless', 'mascot'] as const).map((m) => (
                <button key={m} className={scoreMode === m ? 'active' : ''} onClick={() => setScoreMode(m)}>
                  {MODE_LABEL[m]}
                </button>
              ))}
            </div>
          </div>
          {scores.games === 0 ? (
            <p className="admin-empty">No {MODE_LABEL[scoreMode]} runs in this range</p>
          ) : (
            <>
              <BarChart
                label={`${MODE_LABEL[scoreMode]} final score distribution`}
                color={MODE_COLORS[scoreMode]}
                data={scoreBins(scores.buckets, scores.max ?? 0)}
              />
              <p className="admin-note">
                {fmtNum(scores.games)} runs · mean {scores.mean} · best {scores.max}
              </p>
            </>
          )}
        </div>
      </section>

      <section className="admin-card">
        <h3>Player tiers</h3>
        {!a.tiers.available ? (
          <p className="admin-empty">No tier data yet. Player documents don't have a tier field.</p>
        ) : (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Tier</th>
                  <th className="num">Players in DB</th>
                  <th className="num">Guesses</th>
                  <th className="num">Accuracy</th>
                </tr>
              </thead>
              <tbody>
                {Array.from(new Set([...a.tiers.players.map((t) => t.tier), ...a.tiers.guesses.map((t) => t.tier)])).map((tier) => {
                  const p = a.tiers.players.find((t) => t.tier === tier)
                  const g = a.tiers.guesses.find((t) => t.tier === tier)
                  return (
                    <tr key={tier}>
                      <td>{tier}</td>
                      <td className="num">{fmtNum(p?.players ?? 0)}</td>
                      <td className="num">{fmtNum(g?.guesses ?? 0)}</td>
                      <td className="num">{fmtPct(g?.accuracy ?? null, 0)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="admin-card">
        <button type="button" className="admin-btn-quiet" onClick={() => setShowTable((v) => !v)}>
          {showTable ? 'Hide' : 'Show'} per-day table
        </button>
        {showTable && (
          <div className="admin-table-wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th className="num">Active</th>
                  {MODES.map((m) => (
                    <th key={m} className="num">
                      {MODE_LABEL[m]}
                    </th>
                  ))}
                  <th className="num">Daily starts</th>
                  <th className="num">Win rate</th>
                  <th className="num">Guesses</th>
                </tr>
              </thead>
              <tbody>
                {[...a.days].reverse().map((d) => (
                  <tr key={d.date}>
                    <td>{d.date}</td>
                    <td className="num">{d.active}</td>
                    {MODES.map((m) => (
                      <td key={m} className="num">
                        {d.plays[m]}
                      </td>
                    ))}
                    <td className="num">{d.daily_starts}</td>
                    <td className="num">{fmtPct(d.win_rate, 0)}</td>
                    <td className="num">{d.guesses}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

export default GamesTab
