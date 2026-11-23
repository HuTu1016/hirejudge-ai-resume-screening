import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-control border font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:bg-elevated-muted disabled:text-ink-disabled disabled:border-border-subtle',
  {
    variants: {
      variant: {
        default:
          'border-border-control bg-surface text-ink-primary hover:bg-surface-hover hover:border-border-control-hover active:bg-surface-active',
        primary:
          'border-accent bg-accent text-ink-on-accent hover:bg-accent-hover hover:border-accent-hover active:bg-accent-active',
        danger:
          'border-danger-solid bg-danger-solid text-ink-on-accent hover:bg-danger-solid-hover hover:border-danger-solid-hover',
        ghost:
          'border-transparent bg-transparent text-ink-secondary hover:bg-surface-hover hover:text-ink-primary',
      },
      size: {
        default: 'h-[34px] px-3 text-[13px]',
        sm: 'h-[28px] px-2.5 text-xs',
        icon: 'h-9 w-9 p-0',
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

/** 智筛工程风工具按钮（严格遵循 Tier 2 语义变量与五态交互规范） */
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
