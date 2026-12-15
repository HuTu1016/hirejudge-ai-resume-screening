import * as React from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileWarning,
  LayoutGrid,
  List,
  Mail,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Upload,
  UserX,
  XCircle,
} from 'lucide-react'
import { useWorkbenchStore } from '@/stores/workbench-store'
import {
  downloadExportExcel,
  forceRescreenQuarantined,
  triggerMultiModelArbitration,
  uploadResumeBatch,
} from '@/api/hirejudge'
import type {
  CandidateSummary,
  FunnelStats,
  JobProfile,
  PipelineStage,
  QuarantineDocument,
  RecommendationTier,
  StatusBadgeKind,
} from '@/types/hirejudge'
import { precheckResumeBatch } from '@/utils/file-precheck'
import {
  effectiveScore,
  fmtInt,
  fmtScore,
  formatCandidateLabel,
  formatDisplayText,
  formatModelMode,
  safeText,
  STATUS_BADGE_META,
  TIER_ANCHOR_CLASS,
  TIER_BADGE_VARIANT,
  TIER_BAR_COLOR,
} from '@/utils/formatters'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { BatchEmailDialog, type BatchEmailMode } from '@/components/workbench/BatchEmailDialog'
import { Skeleton } from '@/components/ui/skeleton'
import { TruncatedText } from '@/components/ui/tooltip'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

interface CandidateFeedProps {
  activeJob: JobProfile | null
  funnel: FunnelStats | null
  candidates: CandidateSummary[]
  quarantined: QuarantineDocument[]
  isLoading: boolean
  isFetching: boolean
  isError: boolean
  errorMessage: string | null
  searchInputRef: React.RefObject<HTMLInputElement>
  onRetryFeed: () => void
  onRefreshFeed: () => void
}

const PIPELINE_STAGE_BADGE: Record<
  PipelineStage,
  { label: string; variant: 'neutral' | 'calibrated' | 'success' | 'warning' | 'danger' }
> = {
  screened: { label: '初筛完成', variant: 'neutral' },
  interview_invited: { label: '已约面', variant: 'calibrated' },
  interview_passed: { label: '面试通过', variant: 'success' },
  interview_rejected: { label: '已入人才库', variant: 'warning' },
  offer_approval: { label: 'Offer审批中', variant: 'warning' },
  offer_ready: { label: 'Offer待发', variant: 'calibrated' },
  offer_sent: { label: 'Offer已发', variant: 'success' },
}

function renderStatusBadge(kind: StatusBadgeKind) {
  const meta = STATUS_BADGE_META[kind]
  const Icon =
    kind === 'calibrated'
      ? CheckCircle2
      : kind === 'prompt_injection' || kind === 'knockout_failed'
        ? ShieldAlert
        : AlertTriangle

  return (
    <Badge variant={meta.variant}>
      <Icon className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
      <span>{meta.label}</span>
    </Badge>
  )
}

function GateTrafficIcon({ candidate }: { candidate: CandidateSummary }) {
  if (candidate.hasPromptInjection || candidate.knockoutFailed) {
    return (
      <span
        className="inline-flex h-4 w-4 shrink-0 items-center justify-center text-danger-solid"
        aria-label="门控或安全拦截"
      >
        <XCircle className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
      </span>
    )
  }
  if (candidate.tier === '建议复核' || candidate.statusBadge === 'model_divergence') {
    return (
      <span
        className="inline-flex h-4 w-4 shrink-0 items-center justify-center text-warning-solid"
        aria-label="建议人工复核"
      >
        <AlertTriangle className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
      </span>
    )
  }
  return (
    <span
      className="inline-flex h-4 w-4 shrink-0 items-center justify-center text-success-solid"
      aria-label="门控达标"
    >
      <CheckCircle2 className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
    </span>
  )
}

/** 筛选看板主画布：纯净高对比纸面内容层 + Apple 弹簧毛玻璃批量操作坞 */
export function CandidateFeed({
  activeJob,
  funnel,
  candidates,
  quarantined,
  isLoading,
  isFetching,
  isError,
  errorMessage,
  searchInputRef,
  onRetryFeed,
  onRefreshFeed,
}: CandidateFeedProps) {
  const {
    role,
    viewEpoch,
    tierFilter,
    feedViewMode,
    searchKeyword,
    selectedCandidateIds,
    activeCandidateId,
    batchEmailDraftRequest,
    setTierFilter,
    setFeedViewMode,
    setSearchKeyword,
    toggleSelectCandidate,
    clearSelection,
    openDrawer,
    openCopilotWithPrompt,
    clearBatchEmailDraftRequest,
    setJdDrawerMobileOpen,
    addBatchId,
    toggleIsland,
    showToast,
    registerObjectUrl,
  } = useWorkbenchStore()

  const [quarantineOpen, setQuarantineOpen] = React.useState(false)
  const [isDragOver, setIsDragOver] = React.useState(false)
  const [isUploading, setIsUploading] = React.useState(false)
  const [isArbitrating, setIsArbitrating] = React.useState(false)
  const [isExporting, setIsExporting] = React.useState(false)
  const [piiExportDialogOpen, setPiiExportDialogOpen] = React.useState(false)
  const [batchEmailDialog, setBatchEmailDialog] = React.useState<{
    open: boolean
    mode: BatchEmailMode
  }>({ open: false, mode: 'invite' })
  const [rescreeningDocId, setRescreeningDocId] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (!batchEmailDraftRequest || role !== 'hr_admin') return
    setBatchEmailDialog({ open: true, mode: batchEmailDraftRequest.mode })
    clearBatchEmailDraftRequest()
  }, [batchEmailDraftRequest, role, clearBatchEmailDraftRequest])

  const fileInputRef = React.useRef<HTMLInputElement>(null)
  const scrollContainerRef = React.useRef<HTMLDivElement>(null)
  const dragDepthRef = React.useRef(0)

  const filteredCandidates = React.useMemo(() => {
    const kw = searchKeyword.trim().toLowerCase()
    return candidates
      .filter((c) => (tierFilter === 'all' ? true : c.tier === tierFilter))
      .filter((c) => {
        if (!kw) return true
        const haystack = [
          c.maskedName,
          c.schoolPlaintext,
          c.aiSummary,
          ...c.matchedSkills,
        ]
          .join(' ')
          .toLowerCase()
        return haystack.includes(kw)
      })
  }, [candidates, tierFilter, searchKeyword])

  const shouldVirtualize = filteredCandidates.length > 50
  const rowVirtualizer = useVirtualizer({
    count: shouldVirtualize ? filteredCandidates.length : 0,
    getScrollElement: () => scrollContainerRef.current,
    estimateSize: () => (feedViewMode === 'list' ? 68 : 164),
    overscan: 8,
    getItemKey: (index) => filteredCandidates[index]?.id ?? index,
  })

  const allFilteredSelected =
    filteredCandidates.length > 0 &&
    filteredCandidates.every((c) => selectedCandidateIds.includes(c.id))

  const handleToggleSelectAll = () => {
    if (allFilteredSelected) {
      filteredCandidates.forEach((c) => toggleSelectCandidate(c.id, false))
    } else {
      filteredCandidates.forEach((c) => toggleSelectCandidate(c.id, true))
    }
  }

  const handleFilesSelected = async (fileList: FileList | File[]) => {
    if (role !== 'hr_admin') {
      showToast('仅 HR 管理员权限可执行批量简历上传')
      return
    }
    if (!activeJob) {
      showToast('请先选择或等待岗位配置加载完成后再上传简历')
      return
    }
    const files = Array.from(fileList)
    if (files.length === 0) return

    setIsUploading(true)
    try {
      const check = await precheckResumeBatch(files)
      if (check.rejectedReasons.length > 0) {
        showToast(check.rejectedReasons[0])
      }
      if (check.validFiles.length === 0) {
        return
      }

      const formData = new FormData()
      for (const item of check.validFiles) {
        formData.append('files', item.file, item.file.name)
      }

      const res = await uploadResumeBatch(activeJob.id, formData, {
        roleMode: role,
        viewEpoch,
      })
      addBatchId(res.batchId)
      toggleIsland(true)
      showToast(`已提交 ${check.validFiles.length} 份简历进入筛选队列`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '批量上传失败，请检查后端服务状态')
    } finally {
      setIsUploading(false)
    }
  }

  const handleTriggerUploadClick = () => {
    if (role !== 'hr_admin') {
      showToast('请先切换至「HR 管理员」视角后上传简历')
      return
    }
    fileInputRef.current?.click()
  }

  const handleArbitrateSelected = async () => {
    if (!activeJob || selectedCandidateIds.length === 0) return
    if (role !== 'hr_admin') {
      showToast('多模型交叉仲裁需 HR 管理员权限触发')
      return
    }
    setIsArbitrating(true)
    try {
      await triggerMultiModelArbitration(activeJob.id, selectedCandidateIds, {
        roleMode: role,
        viewEpoch,
      })
      showToast(`已对 ${selectedCandidateIds.length} 位候选人发起三模型仲裁`)
      clearSelection()
      onRefreshFeed()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '仲裁触发失败')
    } finally {
      setIsArbitrating(false)
    }
  }

  const handleExportExcel = async (includeUnmaskedPii: boolean) => {
    if (!activeJob || selectedCandidateIds.length === 0) return
    if (includeUnmaskedPii && role !== 'hr_admin') {
      showToast('解敏全量导出仅限 HR 管理员执行')
      return
    }
    setIsExporting(true)
    try {
      const blob = await downloadExportExcel(
        activeJob.id,
        selectedCandidateIds,
        includeUnmaskedPii,
        { roleMode: role, viewEpoch }
      )
      const url = URL.createObjectURL(blob)
      registerObjectUrl(url)
      const a = document.createElement('a')
      a.href = url
      const suffix = includeUnmaskedPii ? '解敏全量' : '盲筛脱敏'
      a.download = `智筛_${activeJob.title}_${suffix}.xlsx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      setPiiExportDialogOpen(false)
      showToast(`已生成 ${selectedCandidateIds.length} 份候选人${suffix}导出文件`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '导出报表失败')
    } finally {
      setIsExporting(false)
    }
  }

  const handleForceRescreen = async (docId: string) => {
    if (!activeJob || role !== 'hr_admin') {
      showToast('仅 HR 管理员可对隔离区文档触发强制重筛')
      return
    }
    setRescreeningDocId(docId)
    try {
      await forceRescreenQuarantined(activeJob.id, docId, { roleMode: role, viewEpoch })
      showToast('已将该隔离区文档重新送入解析队列')
      onRefreshFeed()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '强制重筛请求失败')
    } finally {
      setRescreeningDocId(null)
    }
  }

  const renderCandidateListRow = (candidate: CandidateSummary, index: number) => {
    const selected = selectedCandidateIds.includes(candidate.id)
    const active = activeCandidateId === candidate.id
    const score = effectiveScore(candidate)
    const showOverrideHint =
      candidate.overrideScore !== null &&
      candidate.overrideScore !== undefined &&
      candidate.overrideScore !== candidate.aiScore

    return (
      <div
        key={candidate.id}
        role="button"
        tabIndex={0}
        onClick={() => openDrawer(candidate.id)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            openDrawer(candidate.id)
          }
        }}
        style={{ animationDelay: `${Math.min(index, 12) * 16}ms` }}
        className={cn(
          'group relative grid cursor-pointer grid-cols-[auto_minmax(180px,1.25fr)_minmax(150px,1fr)_minmax(220px,2fr)_92px] items-center gap-4 border-b border-border-subtle bg-surface px-4 py-3 text-left transition-colors last:border-b-0 hover:bg-surface-hover max-lg:grid-cols-[auto_1fr_auto]',
          (selected || active) && 'bg-accent-soft/80'
        )}
      >
        <span
          className={cn(
            'absolute inset-y-2 left-0 w-[3px] rounded-r-full',
            TIER_ANCHOR_CLASS[candidate.tier]
          )}
          aria-hidden="true"
        />

        <div
          className="flex shrink-0 items-center pl-1"
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
        >
          <input
            type="checkbox"
            checked={selected}
            onChange={() => toggleSelectCandidate(candidate.id)}
            aria-label={`选择候选人 ${formatCandidateLabel(candidate.maskedName)}`}
            className="h-4 w-4 cursor-pointer rounded border-border-control accent-accent"
          />
        </div>

        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <GateTrafficIcon candidate={candidate} />
            <span className="tabular-nums-strict text-[13px] font-semibold text-ink-primary">
              {formatCandidateLabel(candidate.maskedName)}
            </span>
            <span className="rounded-full bg-elevated-muted px-1.5 py-0.5 text-[10px] font-medium text-ink-secondary">
              {formatModelMode(candidate.modelMode)}
            </span>
          </div>
          <TruncatedText
            text={safeText(candidate.schoolPlaintext, '院校信息待补充')}
            className="mt-0.5 block max-w-full text-[11px] text-ink-muted"
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5 max-lg:hidden">
          <Badge variant={TIER_BADGE_VARIANT[candidate.tier]}>{candidate.tier}</Badge>
          {candidate.pipelineStage && candidate.pipelineStage !== 'screened' && (
            <Badge variant={PIPELINE_STAGE_BADGE[candidate.pipelineStage].variant}>
              {PIPELINE_STAGE_BADGE[candidate.pipelineStage].label}
            </Badge>
          )}
          {candidate.statusBadge && renderStatusBadge(candidate.statusBadge)}
        </div>

        <div className="min-w-0 max-lg:hidden">
          <p className="truncate text-xs text-ink-secondary" title={formatDisplayText(candidate.aiSummary)}>
            {safeText(formatDisplayText(candidate.aiSummary), '暂无 AI 初筛摘要，点击行查看原文依据。')}
          </p>
          {candidate.matchedSkills.length > 0 && (
            <div className="mt-1.5 flex flex-wrap items-center gap-1">
              {candidate.matchedSkills.slice(0, 4).map((skill) => (
                <span
                  key={skill}
                  className="rounded-full bg-elevated-muted/85 px-2 py-0.5 text-[10px] font-medium text-ink-secondary"
                >
                  {skill}
                </span>
              ))}
              {candidate.matchedSkills.length > 4 && (
                <span className="text-[10px] text-ink-muted">
                  +{candidate.matchedSkills.length - 4}
                </span>
              )}
            </div>
          )}
        </div>

        <div className="flex flex-col items-end justify-center">
          <div className="flex items-center gap-1.5">
            <Badge variant={TIER_BADGE_VARIANT[candidate.tier]} className="lg:hidden">
              {candidate.tier}
            </Badge>
            <span className="tabular-nums-strict text-base font-semibold leading-none text-ink-primary">
              {fmtScore.format(score)}
            </span>
          </div>
          {showOverrideHint && (
            <span className="tabular-nums-strict mt-0.5 text-[10px] text-ink-muted">
              AI {fmtScore.format(candidate.aiScore)}
            </span>
          )}
          <div
            className="mt-1.5 h-1 w-14 overflow-hidden rounded-full bg-elevated-muted"
            aria-hidden="true"
          >
            <div
              className="h-full rounded-full transition-all duration-300"
              style={{
                width: `${Math.min(100, Math.max(0, score))}%`,
                backgroundColor: TIER_BAR_COLOR[candidate.tier],
              }}
            />
          </div>
        </div>
      </div>
    )
  }

  const renderCandidateCard = (candidate: CandidateSummary, index: number) => {
    const selected = selectedCandidateIds.includes(candidate.id)
    const active = activeCandidateId === candidate.id
    const score = effectiveScore(candidate)
    const showOverrideHint =
      candidate.overrideScore !== null &&
      candidate.overrideScore !== undefined &&
      candidate.overrideScore !== candidate.aiScore

    return (
      <div
        key={candidate.id}
        role="button"
        tabIndex={0}
        onClick={() => openDrawer(candidate.id)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            openDrawer(candidate.id)
          }
        }}
        style={{ animationDelay: `${Math.min(index, 12) * 24}ms` }}
        className={cn(
          'layered-card group relative flex w-full cursor-pointer items-stretch gap-3.5 p-5 text-left',
          (selected || active) && 'is-selected'
        )}
      >
        {/* 左侧极细语义指示条 */}
        <span
          className={cn('w-[3px] shrink-0 rounded-full opacity-90', TIER_ANCHOR_CLASS[candidate.tier])}
          aria-hidden="true"
        />

        {/* 多选复选框 */}
        <div
          className="flex shrink-0 items-start pt-1"
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
        >
          <input
            type="checkbox"
            checked={selected}
            onChange={() => toggleSelectCandidate(candidate.id)}
            aria-label={`选择候选人 ${formatCandidateLabel(candidate.maskedName)}`}
            className="h-4 w-4 cursor-pointer rounded border-border-control accent-accent"
          />
        </div>

        {/* 主内容区 */}
        <div className="min-w-0 flex-1 space-y-2.5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <GateTrafficIcon candidate={candidate} />
                <span className="tabular-nums-strict text-[15px] font-semibold tracking-tight text-ink-primary">
                  {formatCandidateLabel(candidate.maskedName)}
                </span>
                <span className="rounded-full bg-elevated-muted px-2 py-0.5 text-[10px] font-medium text-ink-secondary">
                  {formatModelMode(candidate.modelMode)}
                </span>
                <Badge variant={TIER_BADGE_VARIANT[candidate.tier]}>{candidate.tier}</Badge>
                {candidate.pipelineStage && candidate.pipelineStage !== 'screened' && (
                  <Badge variant={PIPELINE_STAGE_BADGE[candidate.pipelineStage].variant}>
                    {PIPELINE_STAGE_BADGE[candidate.pipelineStage].label}
                  </Badge>
                )}
                {candidate.statusBadge && renderStatusBadge(candidate.statusBadge)}
              </div>
              <TruncatedText
                text={safeText(candidate.schoolPlaintext, '院校信息待补充')}
                className="block max-w-full text-xs text-ink-muted"
              />
            </div>

            {/* 苹果式极简大数字分数展示 */}
            <div className="flex shrink-0 flex-col items-end">
              <div className="tabular-nums-strict text-2xl font-semibold leading-none tracking-tight text-ink-primary">
                {fmtScore.format(score)}
              </div>
              {showOverrideHint && (
                <div className="tabular-nums-strict mt-1 text-[10px] text-ink-muted">
                  AI 原分 {fmtScore.format(candidate.aiScore)}
                </div>
              )}
              <div
                className="mt-2 h-1 w-14 overflow-hidden rounded-full bg-elevated-muted"
                aria-hidden="true"
              >
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{
                    width: `${Math.min(100, Math.max(0, score))}%`,
                    backgroundColor: TIER_BAR_COLOR[candidate.tier],
                  }}
                />
              </div>
            </div>
          </div>

          <p className="wrap-anywhere line-clamp-2 text-[13px] leading-relaxed text-ink-secondary">
            {safeText(candidate.aiSummary, '暂无 AI 初筛摘要，点击卡片查看原文证据。')}
          </p>

          {candidate.matchedSkills.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {candidate.matchedSkills.slice(0, 6).map((skill) => (
                <span
                  key={skill}
                  className="rounded-full bg-elevated-muted/80 px-2.5 py-0.5 text-[11px] font-medium text-ink-secondary"
                >
                  {skill}
                </span>
              ))}
              {candidate.matchedSkills.length > 6 && (
                <span className="text-[11px] text-ink-muted">
                  +{candidate.matchedSkills.length - 6} 项
                </span>
              )}
            </div>
          )}
        </div>
      </div>
    )
  }

  const funnelCards: Array<{
    key: RecommendationTier | 'all'
    label: string
    count: number | null
    sub: string
    dotClass?: string
  }> = [
    {
      key: 'all',
      label: '岗位评估总数',
      count: funnel ? funnel.totalCount : null,
      sub:
        funnel && funnel.averageScore !== null
          ? `生效均分 ${fmtScore.format(funnel.averageScore)}`
          : '暂无均分',
    },
    {
      key: '强烈推荐',
      label: '强烈推荐',
      count: funnel ? funnel.recommendedCount : null,
      sub: '建议优先进入面试',
      dotClass: 'bg-success-solid',
    },
    {
      key: '建议复核',
      label: '建议复核',
      count: funnel ? funnel.reviewCount : null,
      sub: '存在模型分歧或疑点',
      dotClass: 'bg-warning-solid',
    },
    {
      key: '不予推荐',
      label: '初筛淘汰',
      count: funnel ? funnel.rejectedCount : null,
      sub: '硬门槛拦截或低匹配',
      dotClass: 'bg-danger-solid',
    },
  ]

  return (
    <main
      className="relative flex min-w-0 flex-1 flex-col"
      onDragEnter={(e) => {
        if (role !== 'hr_admin') return
        e.preventDefault()
        dragDepthRef.current += 1
        setIsDragOver(true)
      }}
      onDragOver={(e) => {
        if (role !== 'hr_admin') return
        e.preventDefault()
      }}
      onDragLeave={() => {
        if (role !== 'hr_admin') return
        dragDepthRef.current -= 1
        if (dragDepthRef.current <= 0) {
          dragDepthRef.current = 0
          setIsDragOver(false)
        }
      }}
      onDrop={(e) => {
        if (role !== 'hr_admin') return
        e.preventDefault()
        dragDepthRef.current = 0
        setIsDragOver(false)
        if (e.dataTransfer.files?.length) {
          void handleFilesSelected(e.dataTransfer.files)
        }
      }}
    >
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept=".pdf,.docx,.txt,.md"
        className="hidden"
        onChange={(e) => {
          if (e.target.files?.length) {
            void handleFilesSelected(e.target.files)
            e.target.value = ''
          }
        }}
      />

      {activeJob?.vectorDegraded && (
        <div className="flex items-center gap-2 border-b border-warning-border bg-warning-bg/85 px-6 py-2 text-xs text-warning-fg">
          <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>
            当前岗位向量检索引擎处于降级模式，已自动回退至关键词精确匹配（BM25）。
          </span>
        </div>
      )}

      <div
        ref={scrollContainerRef}
        className="main-scroll-safe flex-1 overflow-y-auto px-5 py-6 sm:px-8"
      >
        <div className="mx-auto max-w-[1160px] space-y-6">
          {/* 岗位标题与极简动作区 */}
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="min-w-0 space-y-1">
              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => setJdDrawerMobileOpen(true)}
                  className="inline-flex min-h-[30px] items-center gap-1.5 rounded-full border border-border-subtle bg-surface px-3 text-xs font-medium text-ink-primary shadow-card hover:border-border-control xl:hidden"
                  aria-label="打开岗位与权重配置"
                >
                  <SlidersHorizontal className="h-3.5 w-3.5 text-accent" strokeWidth={1.85} aria-hidden="true" />
                  <span>岗位权重</span>
                </button>
                <h1 className="truncate text-xl font-semibold tracking-tight text-ink-primary sm:text-2xl">
                  {activeJob ? activeJob.title : '智能筛选排名看板'}
                </h1>
                {isFetching && !isLoading && (
                  <RefreshCw
                    className="h-4 w-4 animate-spin text-ink-muted"
                    strokeWidth={1.75}
                    aria-label="正在刷新数据"
                  />
                )}
              </div>
              <p className="text-xs text-ink-muted">
                按生效综合得分降序排列 · 支持 <kbd className="rounded bg-elevated-muted px-1.5 py-0.5 font-mono text-[10px]">⌘K</kbd> 检索与双栏原文证据溯源
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {/* Spotlight 胶囊搜索框 */}
              <div className="relative flex items-center">
                <Search
                  className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-ink-muted"
                  strokeWidth={1.85}
                  aria-hidden="true"
                />
                <input
                  ref={searchInputRef}
                  type="search"
                  value={searchKeyword}
                  onChange={(e) => setSearchKeyword(e.target.value)}
                  placeholder="搜索代号、院校或技能…"
                  className="apple-input min-h-[36px] w-56 rounded-full pl-9 pr-3.5 text-xs placeholder:text-ink-muted sm:w-64"
                />
              </div>

              {role === 'hr_admin' && (
                <Button
                  variant="primary"
                  size="default"
                  loading={isUploading}
                  onClick={handleTriggerUploadClick}
                  className="rounded-full px-4"
                >
                  <Upload className="h-3.5 w-3.5" strokeWidth={1.85} aria-hidden="true" />
                  <span>上传简历</span>
                </Button>
              )}
            </div>
          </div>

          {/* Apple Bento 四格漏斗统计卡片 */}
          <section aria-label="候选人漏斗统计" className="grid grid-cols-2 gap-3.5 lg:grid-cols-4">
            {isLoading
              ? Array.from({ length: 4 }).map((_, idx) => (
                  <div
                    key={idx}
                    className="rounded-card border border-border-subtle bg-surface p-5 shadow-card"
                  >
                    <Skeleton className="h-3.5 w-20" />
                    <Skeleton className="mt-3 h-8 w-16" />
                    <Skeleton className="mt-2 h-3 w-24" />
                  </div>
                ))
              : funnelCards.map((card) => {
                  const isActive = tierFilter === card.key
                  return (
                    <button
                      key={card.key}
                      type="button"
                      onClick={() => setTierFilter(card.key)}
                      className={cn(
                        'apple-squircle rounded-card border p-5 text-left transition-all duration-200',
                        isActive
                          ? 'border-accent bg-surface shadow-[0_0_0_2px_color-mix(in_oklab,var(--accent-primary)_18%,transparent),var(--shadow-glass)]'
                          : 'border-border-subtle bg-surface shadow-card hover:border-border-control hover:shadow-glass'
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-ink-secondary">
                          {card.label}
                        </span>
                        {card.dotClass && (
                          <span className={cn('h-2 w-2 rounded-full', card.dotClass)} aria-hidden="true" />
                        )}
                      </div>
                      <div className="tabular-nums-strict mt-2 text-[28px] font-semibold leading-none tracking-tight text-ink-primary">
                        {card.count !== null ? fmtInt.format(card.count) : '-'}
                      </div>
                      <div className="mt-2 text-[11px] text-ink-muted">{card.sub}</div>
                    </button>
                  )
                })}
          </section>

          {/* 列表控制条 */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex items-center gap-3">
              {filteredCandidates.length > 0 && (
                <label className="inline-flex cursor-pointer select-none items-center gap-2 text-xs font-medium text-ink-secondary">
                  <input
                    type="checkbox"
                    checked={allFilteredSelected}
                    onChange={handleToggleSelectAll}
                    aria-label="全选当前筛选结果"
                    className="h-3.5 w-3.5 cursor-pointer rounded border-border-control accent-accent"
                  />
                  <span>全选当前</span>
                </label>
              )}
              <span className="tabular-nums-strict text-xs text-ink-muted">
                共 {fmtInt.format(filteredCandidates.length)} 位候选人
                {tierFilter !== 'all' ? ` · 档位：${tierFilter}` : ''}
              </span>
            </div>

            <div
              role="group"
              aria-label="候选人展示视图切换"
              className="apple-segmented inline-flex items-center gap-0.5"
            >
              <button
                type="button"
                data-testid="view-mode-card"
                aria-pressed={feedViewMode === 'card'}
                onClick={() => setFeedViewMode('card')}
                className={cn(
                  'apple-segmented-item inline-flex min-h-[28px] items-center gap-1.5 px-3 py-1 text-xs font-medium',
                  feedViewMode === 'card' ? 'text-ink-primary' : 'text-ink-secondary hover:text-ink-primary'
                )}
              >
                <LayoutGrid className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>卡片</span>
              </button>
              <button
                type="button"
                data-testid="view-mode-list"
                aria-pressed={feedViewMode === 'list'}
                onClick={() => setFeedViewMode('list')}
                className={cn(
                  'apple-segmented-item inline-flex min-h-[28px] items-center gap-1.5 px-3 py-1 text-xs font-medium',
                  feedViewMode === 'list' ? 'text-ink-primary' : 'text-ink-secondary hover:text-ink-primary'
                )}
              >
                <List className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>列表</span>
              </button>
            </div>
          </div>

          {/* 候选人主列表区域 */}
          <section aria-label="候选人筛选列表" className="space-y-3">
            {isLoading ? (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {Array.from({ length: 4 }).map((_, idx) => (
                  <div
                    key={idx}
                    className="rounded-card border border-border-subtle bg-surface p-5 shadow-card"
                  >
                    <div className="flex items-center justify-between">
                      <Skeleton className="h-4 w-44" />
                      <Skeleton className="h-6 w-14" />
                    </div>
                    <Skeleton className="mt-3.5 h-3.5 w-full" />
                    <div className="mt-3 flex gap-2">
                      <Skeleton className="h-5 w-16 rounded-full" />
                      <Skeleton className="h-5 w-20 rounded-full" />
                    </div>
                  </div>
                ))}
              </div>
            ) : isError ? (
              <div className="rounded-card border border-danger-border bg-danger-bg p-6 text-danger-fg">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 text-sm font-semibold">
                      <ShieldAlert className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                      <span>无法获取后端筛选数据</span>
                    </div>
                    <p className="text-xs leading-relaxed">
                      {errorMessage || '请确认 FastAPI 后端服务（127.0.0.1:8000）正常运行。'}
                    </p>
                  </div>
                  <Button variant="default" size="sm" onClick={onRetryFeed}>
                    <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>重试拉取</span>
                  </Button>
                </div>
              </div>
            ) : filteredCandidates.length === 0 ? (
              <div className="rounded-card border border-dashed border-border-control bg-surface/85 px-6 py-14 text-center shadow-card">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-elevated-muted text-ink-secondary">
                  <Upload className="h-5 w-5" strokeWidth={1.75} aria-hidden="true" />
                </div>
                <h2 className="mt-4 text-sm font-semibold text-ink-primary">
                  {candidates.length === 0
                    ? '当前岗位暂无已评估候选人'
                    : '没有符合当前筛选条件的候选人'}
                </h2>
                <p className="mx-auto mt-1.5 max-w-md text-xs text-ink-muted">
                  {candidates.length === 0
                    ? role === 'hr_admin'
                      ? '将 PDF / DOCX / TXT 简历拖拽至此画布，或点击右上角「上传简历」启动智能筛选。'
                      : '等待 HR 管理员导入或完成该岗位的简历筛选任务。'
                    : '尝试清空搜索关键词或切换上方的推荐层级过滤卡。'}
                </p>
                {candidates.length > 0 && (tierFilter !== 'all' || searchKeyword) && (
                  <Button
                    variant="default"
                    size="sm"
                    className="mt-4 rounded-full"
                    onClick={() => {
                      setTierFilter('all')
                      setSearchKeyword('')
                    }}
                  >
                    重置过滤条件
                  </Button>
                )}
              </div>
            ) : shouldVirtualize ? (
              <div
                className={cn(
                  feedViewMode === 'list' &&
                    'overflow-hidden rounded-card border border-border-subtle bg-surface shadow-card'
                )}
              >
                {feedViewMode === 'list' && (
                  <div className="grid grid-cols-[auto_minmax(180px,1.25fr)_minmax(150px,1fr)_minmax(220px,2fr)_92px] items-center gap-4 border-b border-border-subtle bg-canvas/80 px-4 py-2.5 text-[11px] font-semibold text-ink-muted max-lg:grid-cols-[auto_1fr_auto]">
                    <span className="w-5" aria-hidden="true" />
                    <span>候选人 / 院校</span>
                    <span className="max-lg:hidden">档位与阶段</span>
                    <span className="max-lg:hidden">AI 评估摘要与核心能力</span>
                    <span className="text-right">生效总分</span>
                  </div>
                )}
                <div
                  style={{
                    height: `${rowVirtualizer.getTotalSize()}px`,
                    width: '100%',
                    position: 'relative',
                  }}
                >
                  {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                    const candidate = filteredCandidates[virtualRow.index]
                    return (
                      <div
                        key={candidate.id}
                        data-index={virtualRow.index}
                        ref={rowVirtualizer.measureElement}
                        style={{
                          position: 'absolute',
                          top: 0,
                          left: 0,
                          width: '100%',
                          transform: `translateY(${virtualRow.start}px)`,
                          paddingBottom: feedViewMode === 'list' ? '0px' : '12px',
                        }}
                      >
                        {feedViewMode === 'list'
                          ? renderCandidateListRow(candidate, virtualRow.index)
                          : renderCandidateCard(candidate, virtualRow.index)}
                      </div>
                    )
                  })}
                </div>
              </div>
            ) : feedViewMode === 'list' ? (
              <div
                data-testid="candidate-list-view"
                className="overflow-hidden rounded-card border border-border-subtle bg-surface shadow-card"
              >
                <div className="grid grid-cols-[auto_minmax(180px,1.25fr)_minmax(150px,1fr)_minmax(220px,2fr)_92px] items-center gap-4 border-b border-border-subtle bg-canvas/80 px-4 py-2.5 text-[11px] font-semibold text-ink-muted max-lg:grid-cols-[auto_1fr_auto]">
                  <span className="w-5" aria-hidden="true" />
                  <span>候选人 / 院校</span>
                  <span className="max-lg:hidden">档位与阶段</span>
                  <span className="max-lg:hidden">AI 评估摘要与核心能力</span>
                  <span className="text-right">生效总分</span>
                </div>
                <div>
                  {filteredCandidates.map((candidate, index) =>
                    renderCandidateListRow(candidate, index)
                  )}
                </div>
              </div>
            ) : (
              <div
                data-testid="candidate-card-view"
                className="grid grid-cols-1 gap-4 lg:grid-cols-2"
              >
                {filteredCandidates.map((candidate, index) =>
                  renderCandidateCard(candidate, index)
                )}
              </div>
            )}
          </section>

          {/* 异常隔离区折叠条 */}
          {quarantined.length > 0 && (
            <section className="overflow-hidden rounded-card border border-warning-border bg-surface shadow-card">
              <button
                type="button"
                onClick={() => setQuarantineOpen((v) => !v)}
                className="flex w-full items-center justify-between px-5 py-3 text-left text-xs font-semibold text-warning-fg transition-colors hover:bg-warning-bg/50"
              >
                <span className="flex items-center gap-2">
                  <FileWarning className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                  <span>异常文档隔离区（{fmtInt.format(quarantined.length)} 份待人工复核）</span>
                </span>
                {quarantineOpen ? (
                  <ChevronUp className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                )}
              </button>

              {quarantineOpen && (
                <div className="divide-y divide-border-subtle border-t border-warning-border px-5 py-2">
                  {quarantined.map((doc) => (
                    <div
                      key={doc.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="font-mono font-semibold text-ink-primary">
                          {doc.maskedFilename}
                        </div>
                        <div className="text-ink-secondary">{doc.reasonText}</div>
                      </div>
                      {role === 'hr_admin' && (
                        <Button
                          variant="default"
                          size="sm"
                          loading={rescreeningDocId === doc.id}
                          onClick={() => void handleForceRescreen(doc.id)}
                        >
                          强制重筛
                        </Button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      </div>

      {/* 拖拽上传毛玻璃蒙层 */}
      {isDragOver && role === 'hr_admin' && (
        <div
          className="glass-panel pointer-events-none absolute inset-4 z-30 flex flex-col items-center justify-center rounded-[24px] border-2 border-dashed border-accent"
          aria-live="polite"
        >
          <span className="flex h-14 w-14 items-center justify-center rounded-full bg-accent-soft text-accent">
            <Upload className="h-6 w-6" strokeWidth={1.85} aria-hidden="true" />
          </span>
          <p className="mt-4 text-base font-semibold text-ink-primary">
            松手即刻提交至「{activeJob?.title ?? '当前岗位'}」解析队列
          </p>
          <p className="mt-1 text-xs text-ink-secondary">
            支持 .pdf / .docx / .txt，自动拦截超限 10MB 与 SHA-256 重复文件
          </p>
        </div>
      )}

      {/* 底部 Apple Liquid Glass 悬浮批量操作坞 */}
      {selectedCandidateIds.length > 0 && (
        <div className="pointer-events-none fixed bottom-6 left-1/2 z-30 -translate-x-1/2 px-4">
          <div className="glass-dock dock-motion pointer-events-auto flex flex-wrap items-center gap-2 rounded-full px-4 py-2">
            <span className="tabular-nums-strict pl-1 pr-2 text-xs font-semibold text-ink-primary">
              已选 {fmtInt.format(selectedCandidateIds.length)} 人
            </span>

            {selectedCandidateIds.length >= 2 && (
              <Button
                variant="default"
                size="sm"
                className="rounded-full"
                onClick={() =>
                  openCopilotWithPrompt(
                    '对比我当前勾选的候选人，从核心技能深度、量化业绩、岗位差距与风险四个维度输出横向对比表格并给出约面优先级建议。'
                  )
                }
              >
                <Bot className="h-3.5 w-3.5 text-accent" strokeWidth={1.85} aria-hidden="true" />
                <span>AI 横向对比</span>
              </Button>
            )}

            {role === 'hr_admin' && (
              <>
                <Button
                  variant="primary"
                  size="sm"
                  className="rounded-full"
                  onClick={() => setBatchEmailDialog({ open: true, mode: 'invite' })}
                >
                  <Mail className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>批量约面</span>
                </Button>
                <Button
                  variant="default"
                  size="sm"
                  className="rounded-full"
                  onClick={() => setBatchEmailDialog({ open: true, mode: 'reject' })}
                >
                  <UserX className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>婉拒入库</span>
                </Button>
                <Button
                  variant="default"
                  size="sm"
                  className="rounded-full"
                  onClick={() => setBatchEmailDialog({ open: true, mode: 'pass' })}
                >
                  <Send className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>面试通过</span>
                </Button>
                <Button
                  variant="default"
                  size="sm"
                  className="rounded-full"
                  loading={isArbitrating}
                  onClick={() => void handleArbitrateSelected()}
                >
                  <Sparkles className="h-3.5 w-3.5 text-accent" strokeWidth={1.75} aria-hidden="true" />
                  <span>三模型仲裁</span>
                </Button>
              </>
            )}

            <Button
              variant="default"
              size="sm"
              className="rounded-full"
              loading={isExporting}
              onClick={() => void handleExportExcel(false)}
            >
              <Download className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>脱敏导出</span>
            </Button>

            {role === 'hr_admin' && (
              <Button
                variant="default"
                size="sm"
                className="rounded-full"
                loading={isExporting}
                onClick={() => setPiiExportDialogOpen(true)}
              >
                <ShieldCheck className="h-3.5 w-3.5 text-admin-fg" strokeWidth={1.75} aria-hidden="true" />
                <span>含实名导出</span>
              </Button>
            )}

            <Button variant="ghost" size="sm" className="rounded-full" onClick={clearSelection}>
              清空
            </Button>
          </div>
        </div>
      )}

      <Dialog open={piiExportDialogOpen} onOpenChange={setPiiExportDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认导出包含候选人实名与联系方式的报表？</DialogTitle>
            <DialogDescription>
              本次将导出 {fmtInt.format(selectedCandidateIds.length)} 位候选人的真实姓名与联系方式明文（永不导出身份证号）。导出动作将强制写入不可篡改审计日志。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setPiiExportDialogOpen(false)}>
              取消
            </Button>
            <Button
              variant="danger"
              loading={isExporting}
              onClick={() => void handleExportExcel(true)}
            >
              确认生成全量 Excel
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <BatchEmailDialog
        open={batchEmailDialog.open}
        mode={batchEmailDialog.mode}
        jobId={activeJob?.id ?? null}
        jobTitle={activeJob?.title ?? ''}
        selectedCandidates={candidates.filter((c) => selectedCandidateIds.includes(c.id))}
        onOpenChange={(open) => setBatchEmailDialog((prev) => ({ ...prev, open }))}
        onCompleted={() => {
          clearSelection()
          onRefreshFeed()
        }}
      />
    </main>
  )
}
