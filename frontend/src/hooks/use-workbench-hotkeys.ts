import { useEffect } from 'react'
import type { RecommendationTier, RoleMode } from '@/types/hirejudge'

interface HotkeyOptions {
  role: RoleMode
  drawerOpen: boolean
  islandOpen: boolean
  dialogOpen: boolean
  evidenceIndices: number[]
  activeEvidenceIndex: number
  onFocusSearch: () => void
  onRequestCloseDrawer: () => void
  onCloseIsland: () => void
  onStepCandidate: (delta: -1 | 1) => void
  onJumpEvidence: (index: number) => void
  onPresetOverride: (tier: RecommendationTier, score: number) => void
}

const INPUT_TAGS = new Set(['INPUT', 'TEXTAREA', 'SELECT'])

/**
 * 全局桌面端快捷键映射与焦点护栏（EXPERIENCE.md §7.1）：
 * - 输入域内（INPUT/TEXTAREA/SELECT/contentEditable）全面让位原生按键
 * - 抽屉 B 仅 HR 管理员响应 1/2/3 快速预填
 */
export function useWorkbenchHotkeys({
  role,
  drawerOpen,
  islandOpen,
  dialogOpen,
  evidenceIndices,
  activeEvidenceIndex,
  onFocusSearch,
  onRequestCloseDrawer,
  onCloseIsland,
  onStepCandidate,
  onJumpEvidence,
  onPresetOverride,
}: HotkeyOptions) {
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      const activeEl = document.activeElement as HTMLElement | null
      const inEditable =
        activeEl !== null &&
        (INPUT_TAGS.has(activeEl.tagName) || activeEl.isContentEditable)

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        if (!dialogOpen) {
          e.preventDefault()
          onFocusSearch()
        }
        return
      }

      if (e.key === 'Escape') {
        if (dialogOpen) return
        if (drawerOpen) {
          e.preventDefault()
          onRequestCloseDrawer()
          return
        }
        if (islandOpen) {
          e.preventDefault()
          onCloseIsland()
        }
        return
      }

      if (inEditable) return

      if (drawerOpen) {
        if (e.key === 'ArrowDown') {
          const inLeftPane = activeEl?.closest('[data-pane-scroll="left"]')
          if (!inLeftPane) {
            e.preventDefault()
            onStepCandidate(1)
          }
          return
        }
        if (e.key === 'ArrowUp') {
          const inLeftPane = activeEl?.closest('[data-pane-scroll="left"]')
          if (!inLeftPane) {
            e.preventDefault()
            onStepCandidate(-1)
          }
          return
        }

        const keyLower = e.key.toLowerCase()
        if ((keyLower === 'j' || keyLower === 'k') && evidenceIndices.length > 0) {
          e.preventDefault()
          const curPos = evidenceIndices.indexOf(activeEvidenceIndex)
          const nextPos =
            keyLower === 'j'
              ? (curPos + 1) % evidenceIndices.length
              : (curPos - 1 + evidenceIndices.length) % evidenceIndices.length
          onJumpEvidence(evidenceIndices[nextPos])
          return
        }

        if (role === 'hr_admin' && (e.key === '1' || e.key === '2' || e.key === '3')) {
          e.preventDefault()
          const map: Record<'1' | '2' | '3', [RecommendationTier, number]> = {
            '1': ['强烈推荐', 88],
            '2': ['建议复核', 72],
            '3': ['不予推荐', 45],
          }
          const [tier, score] = map[e.key]
          onPresetOverride(tier, score)
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [
    role,
    drawerOpen,
    islandOpen,
    dialogOpen,
    evidenceIndices,
    activeEvidenceIndex,
    onFocusSearch,
    onRequestCloseDrawer,
    onCloseIsland,
    onStepCandidate,
    onJumpEvidence,
    onPresetOverride,
  ])
}
