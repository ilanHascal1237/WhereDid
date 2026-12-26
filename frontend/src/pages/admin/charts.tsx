/**
 * Hand-rolled SVG charts for the admin view (no chart library).
 *
 * Colors: single-series charts use --gold. Per-mode series use a fixed
 * categorical order (daily, endless, mascot) validated for colorblind
 * separation and contrast on the pine surfaces; see --viz-* in admin.css.
 */
import React, { useEffect, useRef, useState } from 'react'

export const MODE_COLORS = {
  daily: 'var(--viz-daily)',
  endless: 'var(--viz-endless)',
  mascot: 'var(--viz-mascot)',
} as const

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    setWidth(el.clientWidth)
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver((entries) => setWidth(entries[0].contentRect.width))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

const niceMax = (v: number) => {
  if (v <= 0) return 1
  const p = Math.pow(10, Math.floor(Math.log10(v)))
  const n = v / p
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p
}

// ---------------------------------------------------------------------------
// Sparkline
// ---------------------------------------------------------------------------

const SPARK_DOT_R = 4

interface SparklineProps {
  values: (number | null)[]
  labels?: string[]
  color?: string
  height?: number
  format?: (v: number) => string
  label: string
}

export const Sparkline: React.FC<SparklineProps> = ({
  values,
  labels,
  color = 'var(--gold)',
  height = 40,
  format = (v) => String(v),
  label,
}) => {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const nums = values.map((v) => v ?? 0)
  const max = Math.max(1, ...nums)
  const w = Math.max(width, 1)
  // Inset the line by the end dot's radius plus its stroke, so the dot on
  // the first and last values (and at 0 or the max) isn't cut off.
  const inset = SPARK_DOT_R + 1
  const inner = Math.max(w - 2 * inset, 1)
  const step = values.length > 1 ? inner / (values.length - 1) : 0
  const x = (i: number) => inset + i * step
  const y = (v: number) => height - inset - (v / max) * (height - 2 * inset)
  const points = nums.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  const last = nums.length - 1

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const i = Math.round(((e.clientX - rect.left - inset) / Math.max(rect.width - 2 * inset, 1)) * last)
    setHover(Math.max(0, Math.min(last, i)))
  }

  return (
    <div className="viz-spark" ref={ref}>
      {width > 0 && values.length > 0 && (
        <svg
          width={w}
          height={height}
          role="img"
          aria-label={label}
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        >
          <polyline points={points} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={0} y2={height} className="viz-crosshair" />}
          <circle cx={x(hover ?? last)} cy={y(nums[hover ?? last])} r={SPARK_DOT_R} fill={color} stroke="var(--viz-surface)" strokeWidth={2} />
        </svg>
      )}
      {hover !== null && (
        <div className="viz-tip viz-tip-inline">
          {labels?.[hover] ? `${labels[hover]} · ` : ''}
          <strong>{values[hover] === null ? '—' : format(values[hover] as number)}</strong>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// LineChart (one y-axis, 1-3 series, crosshair tooltip)
// ---------------------------------------------------------------------------

export interface LineSeries {
  name: string
  color: string
  values: (number | null)[]
}

interface LineChartProps {
  series: LineSeries[]
  labels: string[]
  height?: number
  format?: (v: number) => string
  yMax?: number
  label: string
  /** Vertical dashed line at this index, e.g. a server restart. */
  marker?: { index: number; label: string }
}

const PAD = { top: 10, right: 12, bottom: 22, left: 40 }

export const LineChart: React.FC<LineChartProps> = ({
  series,
  labels,
  height = 180,
  format = (v) => v.toLocaleString(),
  yMax,
  label,
  marker,
}) => {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const n = labels.length
  const dataMax = Math.max(0, ...series.flatMap((s) => s.values.map((v) => v ?? 0)))
  const max = yMax ?? niceMax(dataMax)
  const innerW = Math.max(1, width - PAD.left - PAD.right)
  const innerH = height - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (n > 1 ? (i / (n - 1)) * innerW : innerW / 2)
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH
  const ticks = [0, max / 2, max]
  const xTicks = n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...Array(n).keys()]

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const px = e.clientX - rect.left - PAD.left
    const i = n > 1 ? Math.round((px / innerW) * (n - 1)) : 0
    setHover(Math.max(0, Math.min(n - 1, i)))
  }

  const path = (values: (number | null)[]) => {
    let d = ''
    let pen = false
    values.forEach((v, i) => {
      if (v === null) {
        pen = false
        return
      }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`
      pen = true
    })
    return d
  }

  return (
    <div className="viz-chart" ref={ref}>
      {series.length > 1 && (
        <div className="viz-legend">
          {series.map((s) => (
            <span key={s.name}>
              <i style={{ background: s.color }} /> {s.name}
            </span>
          ))}
        </div>
      )}
      {width > 0 && (
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={label}
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} className="viz-grid" />
              <text x={PAD.left - 6} y={y(t)} className="viz-axis" textAnchor="end" dominantBaseline="middle">
                {format(t)}
              </text>
            </g>
          ))}
          {xTicks.map((i) => (
            <text
              key={i}
              x={x(i)}
              y={height - 6}
              className="viz-axis"
              textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}
            >
              {labels[i]}
            </text>
          ))}
          {series.map((s) => (
            <path key={s.name} d={path(s.values)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {marker && (
            <g>
              <line x1={x(marker.index)} x2={x(marker.index)} y1={PAD.top} y2={PAD.top + innerH} className="viz-marker" />
              <text
                x={x(marker.index) + (marker.index > n / 2 ? -6 : 6)}
                y={PAD.top + 10}
                className="viz-axis"
                textAnchor={marker.index > n / 2 ? 'end' : 'start'}
              >
                {marker.label}
              </text>
            </g>
          )}
          {/* a point with a gap on both sides (or a 1-day range) has no line to show it */}
          {series.map((s) =>
            s.values.map((v, i) =>
              v !== null && (s.values[i - 1] ?? null) === null && (s.values[i + 1] ?? null) === null ? (
                <circle key={`${s.name}-${i}`} cx={x(i)} cy={y(v)} r={n === 1 ? 4 : 2} fill={s.color} />
              ) : null
            )
          )}
          {hover !== null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + innerH} className="viz-crosshair" />
              {series.map((s) =>
                s.values[hover] === null ? null : (
                  <circle
                    key={s.name}
                    cx={x(hover)}
                    cy={y(s.values[hover] as number)}
                    r={4}
                    fill={s.color}
                    stroke="var(--viz-surface)"
                    strokeWidth={2}
                  />
                )
              )}
            </g>
          )}
        </svg>
      )}
      {hover !== null && width > 0 && (
        <div
          className="viz-tip"
          style={{
            left: Math.min(Math.max(x(hover) - 70, 0), Math.max(0, width - 150)),
            top: 0,
          }}
        >
          <div className="viz-tip-title">{labels[hover]}</div>
          {series.map((s) => (
            <div key={s.name} className="viz-tip-row">
              <i style={{ background: s.color }} />
              <span>{s.name}</span>
              <strong>{s.values[hover] === null ? '—' : format(s.values[hover] as number)}</strong>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// BarChart (vertical, single series, per-bar tooltip)
// ---------------------------------------------------------------------------

interface BarChartProps {
  data: { label: string; value: number }[]
  color?: string
  height?: number
  format?: (v: number) => string
  label: string
  /** Draw this bar at full strength with its value on top, and the rest dimmed. */
  highlight?: number
}

export const BarChart: React.FC<BarChartProps> = ({
  data,
  color = 'var(--gold)',
  height = 170,
  format = (v) => v.toLocaleString(),
  label,
  highlight,
}) => {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const max = niceMax(Math.max(0, ...data.map((d) => d.value)))
  const innerW = Math.max(1, width - PAD.left - PAD.right)
  const innerH = height - PAD.top - PAD.bottom
  const slot = data.length ? innerW / data.length : innerW
  const barW = Math.max(2, Math.min(28, slot - 2))
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH
  const labelEvery = Math.max(1, Math.ceil(data.length / Math.max(1, Math.floor(innerW / 28))))

  // rounded top, square base anchored to the baseline
  const bar = (x0: number, top: number, w: number, base: number) => {
    const r = Math.min(4, w / 2, base - top)
    return `M${x0},${base}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + w - r}Q${x0 + w},${top} ${x0 + w},${top + r}V${base}Z`
  }

  return (
    <div className="viz-chart" ref={ref}>
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label={label} onPointerLeave={() => setHover(null)}>
          {[0, max / 2, max].map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} className="viz-grid" />
              <text x={PAD.left - 6} y={y(t)} className="viz-axis" textAnchor="end" dominantBaseline="middle">
                {format(t)}
              </text>
            </g>
          ))}
          {data.map((d, i) => {
            const cx = PAD.left + slot * i + slot / 2
            return (
              <g key={d.label} onPointerEnter={() => setHover(i)}>
                <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={innerH} fill="transparent" />
                {d.value > 0 && (
                  <path
                    d={bar(cx - barW / 2, y(d.value), barW, PAD.top + innerH)}
                    fill={color}
                    opacity={(hover ?? highlight ?? i) === i ? 1 : 0.55}
                  />
                )}
                {i === highlight && hover === null && (
                  <text x={cx} y={y(d.value) - 4} className="viz-value" textAnchor="middle">
                    {format(d.value)}
                  </text>
                )}
                {(data.length - 1 - i) % labelEvery === 0 && (
                  <text x={cx} y={height - 6} className="viz-axis" textAnchor="middle">
                    {d.label}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
      )}
      {hover !== null && data[hover] && (
        <div
          className="viz-tip"
          style={{ left: Math.min(Math.max(PAD.left + slot * hover - 50, 0), Math.max(0, width - 130)), top: 0 }}
        >
          <div className="viz-tip-title">{data[hover].label}</div>
          <strong>{format(data[hover].value)}</strong>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// HBarList: labeled horizontal bars (rankings), plain HTML
// ---------------------------------------------------------------------------

interface HBarListProps {
  rows: { label: string; value: number; note?: string; color?: string }[]
  format?: (v: number) => string
  empty?: string
}

export const HBarList: React.FC<HBarListProps> = ({ rows, format = (v) => v.toLocaleString(), empty = 'No data yet' }) => {
  if (!rows.length) return <p className="admin-empty">{empty}</p>
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <ul className="viz-hbars">
      {rows.map((r) => (
        <li key={r.label} title={`${r.label}: ${format(r.value)}${r.note ? ` (${r.note})` : ''}`}>
          <span className="viz-hbar-label">{r.label}</span>
          <span className="viz-hbar-track">
            <span
              className="viz-hbar-fill"
              style={{ width: `${Math.max(2, (r.value / max) * 100)}%`, background: r.color || 'var(--gold)' }}
            />
          </span>
          <span className="viz-hbar-value">
            {format(r.value)}
            {r.note && <small> {r.note}</small>}
          </span>
        </li>
      ))}
    </ul>
  )
}
