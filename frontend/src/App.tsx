import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  fetchCandidateDetail,
  fetchCandidateFeed,
  fetchJobs,
  recalculateJobWeights,
} from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { useWorkbenchHotkeys } from '@/hooks/use-workbench-hotkeys'
import type { DimensionWeights, RecommendationTier } from '@/types/hirejudge'
import { TopGlassBar } from '@/components/workbench/TopGlassBar'
import { JdWeightSidebar } from '@/components/workbench/JdWeightSidebar'
import { CandidateFeed } from '@/components/workbench/CandidateFeed'
import { QueueIsland } from '@/components/workbench/QueueIsland'
import { VerifyDrawer } from '@/components/workbench/VerifyDrawer'
import { JobCreateDialog } from '@/components/workbench/JobCreateDialog'
import { CopilotPanel } from '@/components/workbench/CopilotPanel'
import { TalentPoolView } from '@/components/workbench/TalentPoolView'
import { OfferAndOutboxView } from '@/components/workbench/OfferAndOutboxView'
import { GovernanceAndEvalView } from '@/components/workbench/GovernanceAndEvalView'

/**
 * 智筛 (HireJudge) 工作台根壳体（Apple Liquid Glass 极简空间三层架构）：
 * - 顶层：54px 单行悬浮毛玻璃导航 TopGlassBar（4 大一级视图切换 + 模型池 + 灵动队列 + 双视角）
 * - 主层：按 activeWorkspaceView 平滑切换 筛选看板 / 企业人才库 / Offer 与发件 / 安全与评测
 * - 浮层：双栏证据核验抽屉、AI 副驾驶侧栏、灵动队列浮层与聚焦建岗弹窗
 */
export default function App() {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    darkMode,
    activeWorkspaceView,
    activeJobId,
    activeCandidateId,
    activeEvidenceIndex,
    islandOpen,
    jobCreateDialogOpen,
    copilotOpen,
    overrideDirty,
    toastMessage,
    setActiveJobId,
    openDrawer,
    setActiveEvidenceIndex,
    toggleIsland,
    showToast,
  } = useWorkbenchStore()

  const searchInputRef = React.useRef<HTMLInputElement>(null)

  const [queueActiveCount, setQueueActiveCount] = React.useState(0)
  const [isRecalculating, setIsRecalculating] = React.useState(false)
  const [presetTierRequest, setPresetTierRequest] = React.useState<{
    tier: RecommendationTier
    score: number
    seq: number
  } | null>(null)
  const [externalCloseSeq, setExternalCloseSeq] = React.useState(0)

  // 同步浅色/暗黑模式类名与浏览器状态栏主题色
  React.useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('dark', darkMode)
    root.setAttribute('data-theme', darkMode ? 'dark' : 'light')

    const meta = document.getElementById('theme-color-meta')
    if (meta) {
      const bgCanvas = getComputedStyle(root).getPropertyValue('--bg-canvas').trim()
      if (bgCanvas) {
        meta.setAttribute('content', bgCanvas)
      }
    }
  }, [darkMode])

  // 1. 拉取岗位列表
  const jobsQuery = useQuery({
    queryKey: ['jobs'],
    queryFn: ({ signal }) => fetchJobs({ signal, roleMode: role, viewEpoch }),
  })

  const jobs = jobsQuery.data ?? []

  React.useEffect(() => {
    if (jobs.length > 0 && (!activeJobId || !jobs.some((j) => j.id === activeJobId))) {
      setActiveJobId(jobs[0].id)
    }
  }, [jobs, activeJobId, setActiveJobId])

  const selectedJobId = activeJobId ?? jobs[0]?.id ?? null

  // 2. 拉取岗位聚合看板
  const feedQuery = useQuery({
    queryKey: ['candidateFeed', selectedJobId, role, viewEpoch],
    enabled: Boolean(selectedJobId),
    queryFn: ({ signal }) =>
      fetchCandidateFeed(selectedJobId!, { signal, roleMode: role, viewEpoch }),
  })

  const activeJob =
    feedQuery.data?.job ?? jobs.find((j) => j.id === selectedJobId) ?? null
  const candidates = feedQuery.data?.candidates ?? []
  const quarantined = feedQuery.data?.quarantined ?? []
  const funnel = feedQuery.data?.funnel ?? null

  const hasAnyOverrides = React.useMemo(
    () =>
      candidates.some(
        (c) => c.overrideScore !== null && c.overrideScore !== undefined
      ),
    [candidates]
  )

  const candidateOrder = React.useMemo(
    () => candidates.map((c) => c.id),
    [candidates]
  )

  // 离开页面前的未提交校准草稿护栏
  React.useEffect(() => {
    if (!overrideDirty) return
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [overrideDirty])

  // 3. 拉取当前选中候选人双栏核验详情
  const detailQuery = useQuery({
    queryKey: ['candidateDetail', activeCandidateId, selectedJobId, role, viewEpoch],
    enabled: Boolean(selectedJobId && activeCandidateId),
    meta: { sensitivity: role === 'hr_admin' ? 'admin_only' : 'blind' },
    queryFn: ({ signal }) =>
      fetchCandidateDetail(selectedJobId!, activeCandidateId!, {
        signal,
        roleMode: role,
        viewEpoch,
      }),
  })

  const evidenceIndices = React.useMemo(() => {
    const detail = detailQuery.data
    if (!detail) return []
    const set = new Set<number>()
    for (const sec of detail.sanitizedResumeSections) {
      for (const ev of sec.evidences) {
        set.add(ev.index)
      }
    }
    return Array.from(set).sort((a, b) => a - b)
  }, [detailQuery.data])

  // 注册全局快捷键
  useWorkbenchHotkeys({
    role,
    drawerOpen: Boolean(activeCandidateId),
    islandOpen,
    dialogOpen: jobCreateDialogOpen || copilotOpen,
    evidenceIndices,
    activeEvidenceIndex: activeEvidenceIndex ?? 0,
    onFocusSearch: () => {
      searchInputRef.current?.focus()
      searchInputRef.current?.select()
    },
    onRequestCloseDrawer: () => {
      setExternalCloseSeq((s) => s + 1)
    },
    onCloseIsland: () => {
      toggleIsland(false)
    },
    onStepCandidate: (delta) => {
      if (!activeCandidateId || candidateOrder.length === 0) return
      if (overrideDirty) {
        showToast('当前校准草稿尚未提交，请先保存或放弃后再切换候选人')
        return
      }
      const idx = candidateOrder.indexOf(activeCandidateId)
      const nextIdx = idx + delta
      if (nextIdx >= 0 && nextIdx < candidateOrder.length) {
        openDrawer(candidateOrder[nextIdx])
      }
    },
    onJumpEvidence: (index) => {
      setActiveEvidenceIndex(index)
    },
    onPresetOverride: (tier, score) => {
      setPresetTierRequest((prev) => ({
        tier,
        score,
        seq: (prev?.seq ?? 0) + 1,
      }))
    },
  })

  const handleRecalculateWeights = async (
    weights: DimensionWeights,
    preserveOverrides: boolean
  ) => {
    if (!selectedJobId || role !== 'hr_admin') return
    setIsRecalculating(true)
    try {
      await recalculateJobWeights(
        selectedJobId,
        { weights, preserveOverrides },
        { roleMode: role, viewEpoch }
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['jobs'] }),
        queryClient.invalidateQueries({
          queryKey: ['candidateFeed', selectedJobId],
        }),
      ])
      showToast('四维评估权重已生效，候选人排名已按新规则重算')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '权重重算请求失败')
    } finally {
      setIsRecalculating(false)
    }
  }

  const refreshFeedAndDetail = () => {
    void queryClient.invalidateQueries({ queryKey: ['candidateFeed', selectedJobId] })
    if (activeCandidateId) {
      void queryClient.invalidateQueries({
        queryKey: ['candidateDetail', activeCandidateId],
      })
    }
  }

  const feedIsLoading =
    jobsQuery.isLoading || (Boolean(selectedJobId) && feedQuery.isLoading)
  const feedIsError = jobsQuery.isError || feedQuery.isError
  const feedErrorMessage =
    (jobsQuery.error as Error | undefined)?.message ??
    (feedQuery.error as Error | undefined)?.message ??
    null

  return (
    <div className="apple-workbench-canvas flex h-screen w-screen flex-col overflow-hidden text-ink-primary">
      {/* 顶部单行悬浮毛玻璃导航壳体 */}
      <TopGlassBar queueActiveCount={queueActiveCount} />

      {/* 主工作区：4 大一级视图按需渲染 */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {activeWorkspaceView === 'screening' && (
          <>
            <JdWeightSidebar
              jobs={jobs}
              activeJob={activeJob}
              hasAnyOverrides={hasAnyOverrides}
              isRecalculating={isRecalculating}
              onSelectJob={(id) => setActiveJobId(id)}
              onRecalculate={handleRecalculateWeights}
            />
            <CandidateFeed
              activeJob={activeJob}
              funnel={funnel}
              candidates={candidates}
              quarantined={quarantined}
              isLoading={feedIsLoading}
              isFetching={feedQuery.isFetching || jobsQuery.isFetching}
              isError={feedIsError}
              errorMessage={feedErrorMessage}
              searchInputRef={searchInputRef}
              onRetryFeed={() => {
                void jobsQuery.refetch()
                if (selectedJobId) {
                  void feedQuery.refetch()
                }
              }}
              onRefreshFeed={refreshFeedAndDetail}
            />
          </>
        )}

        {activeWorkspaceView === 'talent_pool' && role === 'hr_admin' && (
          <TalentPoolView jobs={jobs} onRevived={() => refreshFeedAndDetail()} />
        )}

        {activeWorkspaceView === 'offers' && role === 'hr_admin' && (
          <OfferAndOutboxView onOfferChanged={refreshFeedAndDetail} />
        )}

        {activeWorkspaceView === 'governance' && <GovernanceAndEvalView />}
      </div>

      {/* 灵动队列浮层 */}
      <QueueIsland
        onBatchUpdated={refreshFeedAndDetail}
        onActiveCountChange={setQueueActiveCount}
      />

      {/* 双栏证据核验抽屉 */}
      <VerifyDrawer
        jobId={selectedJobId}
        jobTitle={activeJob?.title ?? ''}
        candidateDetail={detailQuery.data}
        isLoading={detailQuery.isLoading}
        isError={detailQuery.isError}
        errorMessage={(detailQuery.error as Error | undefined)?.message ?? null}
        candidateOrder={candidateOrder}
        presetTierRequest={presetTierRequest}
        externalCloseSeq={externalCloseSeq}
        onRetryDetail={() => void detailQuery.refetch()}
        onOverrideSuccess={refreshFeedAndDetail}
      />

      {/* 聚焦弹窗：新建岗位与 JD 智能解析 */}
      <JobCreateDialog />

      {/* AI 招聘智能体问答副驾驶毛玻璃侧栏 */}
      <CopilotPanel
        activeJob={activeJob}
        activeCandidateCode={detailQuery.data?.maskedName ?? null}
      />

      {/* Apple 极简悬浮 Toast 胶囊 */}
      {toastMessage && (
        <div
          role="status"
          aria-live="polite"
          className="pointer-events-none fixed bottom-6 left-1/2 z-[60] -translate-x-1/2 px-4"
        >
          <div className="glass-dock dock-motion rounded-full px-5 py-2.5 text-xs font-medium text-ink-primary">
            {toastMessage}
          </div>
        </div>
      )}
    </div>
  )
}
