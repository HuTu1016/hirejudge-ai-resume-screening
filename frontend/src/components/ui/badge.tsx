import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '@/lib/utils'

const badgeVariants = cva(
  'inline-flex items-center gap-1 whitespace-nowrap rounded-badge border px-2.5 py-0.5 text-[11px] font-medium leading-[1.35] transition-colors duration-150',
  {
    variants: {
      variant: {
        neutral: 'border-border-subtle bg-elevated-muted/75 text-ink-secondary',
        blind: 'border-blind-border bg-blind-bg text-blind-fg',
        admin: 'border-admin-border bg-admin-bg text-admin-fg',
        success: 'border-success-border bg-success-bg text-success-fg hover:bg-success-bg-hover',
        warning: 'border-warning-border bg-warning-bg text-warning-fg hover:bg-warning-bg-hover',
        danger: 'border-danger-border bg-danger-bg text-danger-fg hover:bg-danger-bg-hover',
        calibrated: 'border-calibrated-border bg-calibrated-bg text-calibrated-fg',
      },
    },
    defaultVariants: {
      variant: 'neutral',
    },
  }
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

/** Apple 极简胶囊徽标（双通道语义编码，圆润胶囊形态） */
export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />
}
