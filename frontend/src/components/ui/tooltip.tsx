import * as React from 'react'
import * as TooltipPrimitive from '@radix-ui/react-tooltip'
import { cn } from '@/lib/utils'

export const TooltipProvider = TooltipPrimitive.Provider
export const Tooltip = TooltipPrimitive.Root
export const TooltipTrigger = TooltipPrimitive.Trigger

export const TooltipContent = React.forwardRef<
  React.ElementRef<typeof TooltipPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof TooltipPrimitive.Content>
>(({ className, sideOffset = 6, ...props }, ref) => (
  <TooltipPrimitive.Portal>
    <TooltipPrimitive.Content
      ref={ref}
      sideOffset={sideOffset}
      className={cn(
        'z-50 max-w-[320px] rounded-badge border border-border-subtle bg-ink-primary px-2.5 py-1.5 text-xs leading-snug text-surface shadow-floating',
        className
      )}
      {...props}
    />
  </TooltipPrimitive.Portal>
))
TooltipContent.displayName = TooltipPrimitive.Content.displayName

/** 仅当发生真实文本溢出截断时才激活 Tooltip（支持键盘 Focus） */
export function TruncatedText({
  text,
  className,
}: {
  text: string
  className?: string
}) {
  const ref = React.useRef<HTMLSpanElement>(null)
  const [truncated, setTruncated] = React.useState(false)

  const checkOverflow = () => {
    const el = ref.current
    if (el) {
      setTruncated(el.scrollWidth > el.clientWidth)
    }
  }

  return (
    <Tooltip open={truncated ? undefined : false}>
      <TooltipTrigger asChild>
        <span
          ref={ref}
          tabIndex={0}
          onMouseEnter={checkOverflow}
          onFocus={checkOverflow}
          className={cn('block min-w-0 truncate', className)}
        >
          {text}
        </span>
      </TooltipTrigger>
      <TooltipContent className="wrap-anywhere">{text}</TooltipContent>
    </Tooltip>
  )
}
