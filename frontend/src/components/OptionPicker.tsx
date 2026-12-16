import React, { useRef } from 'react'
import { Difficulty } from '../types'

export interface Option<T extends string> {
  value: T
  label: string
}

interface OptionPickerProps<T extends string> {
  label: string
  options: Option<T>[]
  value: T
  onChange: (value: T) => void
  disabled?: boolean
  className?: string
}

/**
 * Segmented control used for difficulty, league, mode and theme. Follows the
 * WAI-ARIA radio group pattern: one tab stop, arrow keys move the selection.
 */
function OptionPicker<T extends string>({
  label,
  options,
  value,
  onChange,
  disabled = false,
  className = '',
}: OptionPickerProps<T>) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])

  const handleKeyDown = (e: React.KeyboardEvent, index: number) => {
    const step =
      e.key === 'ArrowRight' || e.key === 'ArrowDown'
        ? 1
        : e.key === 'ArrowLeft' || e.key === 'ArrowUp'
          ? -1
          : 0
    let next = -1
    if (step) next = (index + step + options.length) % options.length
    if (e.key === 'Home') next = 0
    if (e.key === 'End') next = options.length - 1
    if (next < 0) return
    e.preventDefault()
    onChange(options[next].value)
    refs.current[next]?.focus()
  }

  return (
    <div className={`option-picker ${className}`.trim()} role="radiogroup" aria-label={label}>
      {options.map((o, i) => {
        const selected = o.value === value
        return (
          <button
            key={o.value}
            ref={(el) => { refs.current[i] = el }}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            className={`option-button${selected ? ' selected' : ''}`}
            onClick={() => !selected && onChange(o.value)}
            onKeyDown={(e) => handleKeyDown(e, i)}
            disabled={disabled}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

export const DIFFICULTY_OPTIONS: Option<Difficulty>[] = [
  { value: 'easy', label: 'Easy' },
  { value: 'medium', label: 'Medium' },
  { value: 'hard', label: 'Hard' },
]

export default OptionPicker
