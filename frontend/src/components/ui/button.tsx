import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-control border font-medium transition-all duration-150 active:scale-[0.985] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100',
  {
    variants: {
      variant: {
        default:
          'border-border-control bg-surface text-ink-primary shadow-[0_1px_2px_rgba(0,0,0,0.03)] hover:bg-surface-hover hover:border-border-control-hover active:bg-surface-active',
        primary:
          'border-transparent bg-accent text-ink-on-accent shadow-[0_1px_3px_rgba(0,113,227,0.28)] hover:bg-accent-hover active:bg-accent-active',
        danger:
          'border-transparent bg-danger-solid text-ink-on-accent shadow-[0_1px_3px_rgba(215,0,21,0.24)] hover:bg-danger-solid-hover',
        ghost:
          'border-transparent bg-transparent text-ink-secondary hover:bg-elevated-muted/75 hover:text-ink-primary',
        glass:
          'glass-panel text-ink-primary hover:bg-surface active:scale-[0.985]',
      },
      size: {
        default: 'min-h-[34px] px-3.5 py-1.5 text-[13px]',
        sm: 'min-h-[28px] px-2.5 py-1 text-xs',
        icon: 'h-9 w-9 p-0 rounded-full',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  /** 加载锁定态：保持按钮布局紧凑且禁用重复提交 */
  loading?: boolean
}

/** Apple 极简交互按钮（无固定 height 截断，支持玻璃与主色态） */
export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, loading = false, disabled, children, type = 'button', ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        disabled={disabled || loading}
        className={cn(buttonVariants({ variant, size }), className)}
        {...props}
      >
        {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
        {children}
      </button>
    )
  }
)
Button.displayName = 'Button'
