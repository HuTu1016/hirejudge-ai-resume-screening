import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * 抽屉 B 左栏 38% 黄金阅读位平滑滚动与 1200ms 脉冲高光 Hook（EXPERIENCE.md §4.5）
 */
export function useEvidenceScroll() {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const itemRefs = useRef<Record<number, HTMLElement | null>>({})
  const [pulsingIndex, setPulsingIndex] = useState<number>(0)
  const pulseTimer = useRef<number | null>(null)

  useEffect(() => {
    return () => {
      if (pulseTimer.current) window.clearTimeout(pulseTimer.current)
    }
  }, [])

  const scrollToEvidence = useCallback((evidenceIndex: number) => {
    const container = containerRef.current
    const target = itemRefs.current[evidenceIndex]
    if (!container || !target) return

    const cRect = container.getBoundingClientRect()
    const tRect = target.getBoundingClientRect()
    const idealTop =
      container.scrollTop + (tRect.top - cRect.top) - container.clientHeight * 0.38 + tRect.height / 2
    const clampedTop = Math.max(0, Math.min(idealTop, container.scrollHeight - container.clientHeight))
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

    container.scrollTo({
      top: clampedTop,
      behavior: reduceMotion ? 'auto' : 'smooth',
    })

    if (!reduceMotion) {
      if (pulseTimer.current) window.clearTimeout(pulseTimer.current)
      setPulsingIndex(0)
      requestAnimationFrame(() => {
        setPulsingIndex(evidenceIndex)
        pulseTimer.current = window.setTimeout(() => setPulsingIndex(0), 1200)
      })
    }
  }, [])

  const registerEvidenceNode = useCallback((index: number, el: HTMLElement | null) => {
    itemRefs.current[index] = el
  }, [])

  return { containerRef, registerEvidenceNode, pulsingIndex, scrollToEvidence }
}
