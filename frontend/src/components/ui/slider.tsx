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

/** 四维动态权重滑块（三态语义着色：合法主蓝 / 失衡警告红 / 盲筛只读灰） */
export function WeightSlider({
  id,
  label,
  value,
  disabled = false,
  state = 'valid',
  onChange,
}: WeightSliderProps) {
  const accentStyle: React.CSSProperties = {
    accentColor:
      disabled || state === 'readonly'
        ? 'var(--blind-fg)'
        : state === 'invalid'
          ? 'var(--danger-solid)'
          : 'var(--accent-primary)',
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-[13px]">
        <label htmlFor={id} className="text-ink-secondary">
          {label}
        </label>
        <span
          className={cn(
            'tabular-nums-strict font-medium',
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
        style={accentStyle}
        className={cn(
          'h-1.5 w-full cursor-pointer appearance-none rounded-full border border-border-subtle bg-elevated-muted disabled:cursor-not-allowed disabled:opacity-65'
        )}
      />
    </div>
  )
}
