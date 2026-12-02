import * as React from 'react'
import { cn } from '@/lib/utils'

export interface WeightSliderProps {
  id: string
  label: string
  value: number
  disabled?: boolean
  state?: 'valid' | 'invalid' | 'readonly'
  onChange?: (next: number) => void
}

/** 四维动态权重滑块（Apple 极简填充进度轨 + 细腻圆润拇指） */
export function WeightSlider({
  id,
  label,
  value,
  disabled = false,
  state = 'valid',
  onChange,
}: WeightSliderProps) {
  const fillColor =
    disabled || state === 'readonly'
      ? 'var(--blind-fg)'
      : state === 'invalid'
        ? 'var(--danger-solid)'
        : 'var(--accent-primary)'

  const clamped = Math.max(0, Math.min(100, value))

  const trackStyle = {
    '--slider-thumb-color': fillColor,
    background: `linear-gradient(to right, ${fillColor} 0%, ${fillColor} ${clamped}%, var(--bg-elevated-muted) ${clamped}%, var(--bg-elevated-muted) 100%)`,
  } as React.CSSProperties

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-xs">
        <label htmlFor={id} className="font-medium text-ink-secondary">
          {label}
        </label>
        <span
          className={cn(
            'tabular-nums-strict font-semibold',
            state === 'invalid' ? 'text-danger-fg' : 'text-ink-primary'
          )}
        >
          {value}%
        </span>
      </div>
      <input
        id={id}
        type="range"
        min={0}
        max={100}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange?.(Number(e.target.value))}
        style={trackStyle}
        className="apple-range w-full cursor-pointer disabled:cursor-not-allowed disabled:opacity-55"
      />
    </div>
  )
}
