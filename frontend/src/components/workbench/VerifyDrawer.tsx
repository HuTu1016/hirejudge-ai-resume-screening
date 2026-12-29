import * as React from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  FileCheck2,
  FileCode2,
  Mail,
  MessageSquareText,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  X,
} from 'lucide-react'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { ApiError } from '@/api/client'
import {
  generateCandidateP0Questions,
  resetScoreOverride,
  submitInterviewFeedback,
  submitScoreOverride,
} from '@/api/hirejudge'
import { DIMENSION_LABELS, PIPELINE_STAGE_LABELS } from '@/constants/labels'
import type {
  CandidateDetail,
  RecommendationTier,
} from '@/types/hirejudge'
import { useEvidenceScroll } from '@/hooks/use-evidence-scroll'
import {
  effectiveScore,
  fmtScore,
  formatCandidateLabel,
  formatDisplayText,
  formatEvidenceTag,
  formatModelMode,
  formatQuestionPriority,
  resolveCandidateName,
  safeText,
  STATUS_BADGE_META,
  TIER_BADGE_VARIANT,
} from '@/utils/formatters'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

interface VerifyDrawerProps {
  jobId: string | null
  jobTitle?: string
  candidateDetail: CandidateDetail | undefined
  isLoading: boolean
  isError: boolean
  errorMessage: string | null
  candidateOrder: string[]
  presetTierRequest: { tier: RecommendationTier; score?: number; seq: number } | null
  externalCloseSeq: number
  onRetryDetail: () => void
  onOverrideSuccess: () => void
}

type InspectorTab = 'evidence' | 'questions' | 'interview' | 'override'

const TIER_OPTIONS: RecommendationTier[] = ['强烈推荐', '建议复核', '不予推荐']

const DRAWER_WIDTH_STORAGE_KEY = 'hj_verify_drawer_width'
const DEFAULT_DRAWER_WIDTH = 640
const MIN_DRAWER_WIDTH = 460
const MAX_DRAWER_WIDTH = 1320
const SPLIT_LAYOUT_BREAKPOINT = 960

function computeMaxDrawerWidth(): number {
  if (typeof window === 'undefined') return MAX_DRAWER_WIDTH
  return Math.max(MIN_DRAWER_WIDTH, Math.min(MAX_DRAWER_WIDTH, window.innerWidth - 48))
}

function readSavedDrawerWidth(): number {
  if (typeof window === 'undefined') return DEFAULT_DRAWER_WIDTH
  try {
    const raw = window.localStorage.getItem(DRAWER_WIDTH_STORAGE_KEY)
    const parsed = raw ? Number(raw) : NaN
    if (Number.isFinite(parsed) && parsed >= MIN_DRAWER_WIDTH) {
      return Math.min(parsed, computeMaxDrawerWidth())
    }
  } catch {
    // 忽略隐私模式或存储受限错误
  }
  return Math.min(DEFAULT_DRAWER_WIDTH, computeMaxDrawerWidth())
}

/**
 * 双栏证据核验抽屉（Apple Inspector 分段架构）：
 * - 左栏 45%：高对比可读纸面简历原文 + [E#] 证据锚点轨道 + 按需解敏槽位
 * - 右栏 55%：4 个清晰分段 Tab（评估证据 / P0 面试题 / 面试与定薪 / 人工校准），彻底消除 2000px 长滚动过载
 */
export function VerifyDrawer({
  jobId,
  jobTitle = '',
  candidateDetail,
  isLoading,
  isError,
  errorMessage,
  candidateOrder,
  presetTierRequest,
  externalCloseSeq,
  onRetryDetail,
  onOverrideSuccess,
}: VerifyDrawerProps) {
  const {
    role,
    systemRole,
    currentUser,
    viewEpoch,
    activeCandidateId,
    activeEvidenceIndex,
    drawerTab,
    overrideDirty,
    closeDrawer,
    openDrawer,
    openCopilotWithPrompt,
    setActiveEvidenceIndex,
    setDrawerTab,
    setOverrideDirty,
    openOfferDraftForCandidate,
    requestOpenBatchEmailFromCopilot,
    setReturnToCandidate,
    showToast,
  } = useWorkbenchStore()

  const { containerRef, registerEvidenceNode, pulsingIndex, scrollToEvidence } =
    useEvidenceScroll()

  const [rightTab, setRightTab] = React.useState<InspectorTab>('evidence')
  const [showPayloadDiff, setShowPayloadDiff] = React.useState(false)

  // 人工校准表单状态
  const [scoreInput, setScoreInput] = React.useState('')
  const [tierInput, setTierInput] = React.useState<RecommendationTier>('建议复核')
  const [reasonInput, setReasonInput] = React.useState('')
  const [highRiskAck, setHighRiskAck] = React.useState(false)
  const [formError, setFormError] = React.useState<string | null>(null)
  const [conflictAlert, setConflictAlert] = React.useState<string | null>(null)
  const [isSubmittingOverride, setIsSubmittingOverride] = React.useState(false)
  const [isResettingOverride, setIsResettingOverride] = React.useState(false)

  // 面试题与面评状态
  const [isGeneratingQuestions, setIsGeneratingQuestions] = React.useState(false)
  const [isSubmittingFeedback, setIsSubmittingFeedback] = React.useState(false)
  const [feedbackDecision, setFeedbackDecision] = React.useState<'pass' | 'reject'>('pass')
  const [feedbackScore, setFeedbackScore] = React.useState(88)
  const [feedbackInterviewer, setFeedbackInterviewer] = React.useState('业务面试官')
  const [feedbackSummary, setFeedbackSummary] = React.useState('')
  const [discardDialogOpen, setDiscardDialogOpen] = React.useState(false)

  // 可拖拽侧边栏宽度状态（支持持久化与视口自适应上限）
  const [drawerWidth, setDrawerWidth] = React.useState<number>(() => readSavedDrawerWidth())
  const [maxDrawerWidth, setMaxDrawerWidth] = React.useState<number>(() => computeMaxDrawerWidth())
  const [isResizing, setIsResizing] = React.useState(false)
  const resizeOriginRef = React.useRef<{ startX: number; startWidth: number } | null>(null)

  React.useEffect(() => {
    const handleWindowResize = () => {
      const nextMax = computeMaxDrawerWidth()
      setMaxDrawerWidth(nextMax)
      setDrawerWidth((prev) => Math.min(prev, nextMax))
    }
    window.addEventListener('resize', handleWindowResize)
    return () => window.removeEventListener('resize', handleWindowResize)
  }, [])

  React.useEffect(() => {
    if (!isResizing) return
    const prevCursor = document.body.style.cursor
    const prevUserSelect = document.body.style.userSelect
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    return () => {
      document.body.style.cursor = prevCursor
      document.body.style.userSelect = prevUserSelect
    }
  }, [isResizing])

  const persistDrawerWidth = React.useCallback((width: number) => {
    try {
      window.localStorage.setItem(DRAWER_WIDTH_STORAGE_KEY, String(Math.round(width)))
    } catch {
      // 忽略存储受限错误
    }
  }, [])

  const handleResizePointerDown = React.useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0) return
      e.preventDefault()
      e.currentTarget.setPointerCapture(e.pointerId)
      resizeOriginRef.current = { startX: e.clientX, startWidth: drawerWidth }
      setIsResizing(true)
    },
    [drawerWidth]
  )

  const handleResizePointerMove = React.useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      const origin = resizeOriginRef.current
      if (!origin) return
      const deltaX = origin.startX - e.clientX
      const limit = computeMaxDrawerWidth()
      const nextWidth = Math.max(MIN_DRAWER_WIDTH, Math.min(limit, Math.round(origin.startWidth + deltaX)))
      setDrawerWidth(nextWidth)
    },
    []
  )

  const finishResize = React.useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!resizeOriginRef.current) return
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId)
      }
      const deltaX = resizeOriginRef.current.startX - e.clientX
      const limit = computeMaxDrawerWidth()
      const finalWidth = Math.max(
        MIN_DRAWER_WIDTH,
        Math.min(limit, Math.round(resizeOriginRef.current.startWidth + deltaX))
      )
      resizeOriginRef.current = null
      setIsResizing(false)
      setDrawerWidth(finalWidth)
      persistDrawerWidth(finalWidth)
    },
    [persistDrawerWidth]
  )

  const handleResizeKeyDown = React.useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      const step = e.shiftKey ? 80 : 32
      if (e.key === 'ArrowLeft') {
        e.preventDefault()
        setDrawerWidth((prev) => {
          const next = Math.min(computeMaxDrawerWidth(), prev + step)
          persistDrawerWidth(next)
          return next
        })
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        setDrawerWidth((prev) => {
          const next = Math.max(MIN_DRAWER_WIDTH, prev - step)
          persistDrawerWidth(next)
          return next
        })
      }
    },
    [persistDrawerWidth]
  )

  const handleResizeReset = React.useCallback(() => {
    const next = Math.min(DEFAULT_DRAWER_WIDTH, computeMaxDrawerWidth())
    setDrawerWidth(next)
    persistDrawerWidth(next)
  }, [persistDrawerWidth])

  const effectiveDrawerWidth = Math.min(drawerWidth, maxDrawerWidth)
  const isSplitLayout = effectiveDrawerWidth >= SPLIT_LAYOUT_BREAKPOINT

  const isAdmin = role === 'hr_admin'
  const canInterview = isAdmin || systemRole === 'interviewer'

  React.useEffect(() => {
    if (currentUser?.displayName) {
      setFeedbackInterviewer(currentUser.displayName)
    }
  }, [currentUser?.displayName])

  // 切换候选人或角色时重置表单提示
  React.useEffect(() => {
    setShowPayloadDiff(false)
    setFormError(null)
    setConflictAlert(null)
    if (!isAdmin) {
      setRightTab((prev) => {
        if (prev === 'override') return 'evidence'
        if (prev === 'interview' && !canInterview) return 'evidence'
        return prev
      })
    }
  }, [activeCandidateId, role, viewEpoch, isAdmin, canInterview])

  React.useEffect(() => {
    if (!candidateDetail) return
    const currentScore = effectiveScore(candidateDetail)
    setScoreInput(String(currentScore))
    setTierInput(candidateDetail.tier)
    setReasonInput('')
    setHighRiskAck(false)
    setFormError(null)
    setConflictAlert(null)
    setOverrideDirty(false)
  }, [
    candidateDetail?.id,
    candidateDetail?.aiScore,
    candidateDetail?.overrideScore,
    candidateDetail?.tier,
    setOverrideDirty,
  ])

  // 仅在处于「人工校准」分段时响应 1/2/3 快捷预选，避免浏览简历时误触锁死导航；再按同键可收回
  React.useEffect(() => {
    if (!presetTierRequest || role !== 'hr_admin' || !candidateDetail) return
    if (rightTab !== 'override') return
    if (
      overrideDirty &&
      tierInput === presetTierRequest.tier &&
      reasonInput.trim() === ''
    ) {
      setScoreInput(String(effectiveScore(candidateDetail)))
      setTierInput(candidateDetail.tier)
      setOverrideDirty(false)
      showToast('已收回快捷预选')
      return
    }
    setTierInput(presetTierRequest.tier)
    if (typeof presetTierRequest.score === 'number') {
      setScoreInput(String(presetTierRequest.score))
    }
    setOverrideDirty(true)
    showToast(`已预选「${presetTierRequest.tier}」，补充理由后提交（再按同键可收回）`)
  }, [presetTierRequest, role, candidateDetail, rightTab, overrideDirty, tierInput, reasonInput, setOverrideDirty, showToast])

  // 响应全局 Esc 键的脏草稿检查关闭信号
  React.useEffect(() => {
    if (externalCloseSeq === 0) return
    if (overrideDirty) {
      setDiscardDialogOpen(true)
    } else {
      closeDrawer()
    }
  }, [externalCloseSeq, overrideDirty, closeDrawer])

  // 当 store 的 activeEvidenceIndex 变化（含 J/K 键盘步进）时，驱动滚动与脉冲
  React.useEffect(() => {
    if (!activeEvidenceIndex || !candidateDetail) return
    let fallback = false
    for (const sec of candidateDetail.sanitizedResumeSections) {
      const hit = sec.evidences.find((e) => e.index === activeEvidenceIndex)
      if (hit) {
        fallback = Boolean(hit.crossPageFallback)
        break
      }
    }
    scrollToEvidence(activeEvidenceIndex)
    if (fallback) {
      showToast('原文排版复杂，已定位至该段落所属经历上下文')
    }
  }, [activeEvidenceIndex, candidateDetail, drawerTab, scrollToEvidence, showToast])

  if (!activeCandidateId) {
    return null
  }

  const currentIdx = candidateOrder.indexOf(activeCandidateId)
  const prevId = currentIdx > 0 ? candidateOrder[currentIdx - 1] : null
  const nextId =
    currentIdx >= 0 && currentIdx < candidateOrder.length - 1
      ? candidateOrder[currentIdx + 1]
      : null

  const requestClose = () => {
    if (overrideDirty) {
      setDiscardDialogOpen(true)
      return
    }
    closeDrawer()
  }

  const handleEvidenceJump = (evidenceIndex: number) => {
    setActiveEvidenceIndex(evidenceIndex)
    if (drawerTab === 'right') {
      setDrawerTab('left')
    }
  }

  const handleSubmitOverride = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!jobId || !candidateDetail || role !== 'hr_admin') return
    setFormError(null)
    setConflictAlert(null)

    const trimmedScore = scoreInput.trim()
    if (trimmedScore === '') {
      setFormError('请输入校准分数（允许 0 至 100 分）')
      return
    }
    const parsedScore = Number(trimmedScore)
    if (!Number.isFinite(parsedScore) || parsedScore < 0 || parsedScore > 100) {
      setFormError('校准分数必须为 0 ~ 100 之间的有效数值')
      return
    }

    const trimmedReason = reasonInput.trim()
    if (trimmedReason.length < 5) {
      setFormError('人工校准理由不得少于 5 个有效字符')
      return
    }

    const isHighRisk = candidateDetail.hasPromptInjection || candidateDetail.knockoutFailed
    if (isHighRisk && !highRiskAck) {
      setFormError('该候选人触发了安全或硬门槛告警，请勾选高风险放行确认框')
      return
    }

    setIsSubmittingOverride(true)
    try {
      await submitScoreOverride(
        jobId,
        candidateDetail.id,
        {
          score: parsedScore,
          tier: tierInput,
          reason: trimmedReason,
          highRiskAcknowledged: highRiskAck,
          expectedVersion: candidateDetail.version,
        },
        { roleMode: role, viewEpoch }
      )
      setOverrideDirty(false)
      showToast(`已提交 ${resolveCandidateName(candidateDetail.realName, candidateDetail.maskedName)} 的人工校准评分`)
      onOverrideSuccess()
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflictAlert(
          '其他同事刚刚更新了这位候选人的评分。您的修改草稿已保留，请刷新查看最新记录后再提交。'
        )
      } else {
        setFormError(err instanceof Error ? err.message : '提交人工校准失败')
      }
    } finally {
      setIsSubmittingOverride(false)
    }
  }

  const handleResetOverride = async () => {
    if (!jobId || !candidateDetail || role !== 'hr_admin' || isResettingOverride) return
    setIsResettingOverride(true)
    setFormError(null)
    try {
      await resetScoreOverride(jobId, candidateDetail.id, { roleMode: role, viewEpoch })
      setOverrideDirty(false)
      showToast(
        `已撤回人工校准，恢复 ${resolveCandidateName(candidateDetail.realName, candidateDetail.maskedName)} 的 AI 初评（${fmtScore.format(candidateDetail.aiScore)} 分）`
      )
      onOverrideSuccess()
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '恢复 AI 初评失败，请稍后重试')
    } finally {
      setIsResettingOverride(false)
    }
  }

  const handleGenerateP0Questions = async () => {
    if (!jobId || !candidateDetail || !canInterview) return
    setIsGeneratingQuestions(true)
    try {
      const res = await generateCandidateP0Questions(jobId, candidateDetail.id, {
        roleMode: role,
        viewEpoch,
      })
      showToast(
        `已为 ${resolveCandidateName(candidateDetail.realName, candidateDetail.maskedName)} 生成 ${res.questions.length} 道核心必问面试题（${
          res.generatedBy === 'llm' ? '大模型深度分析' : '规则锚定兜底'
        }）`
      )
      onOverrideSuccess()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '核心面试题生成失败')
    } finally {
      setIsGeneratingQuestions(false)
    }
  }

  const handleCopyInterviewSheet = async () => {
    const qs = candidateDetail?.interviewQuestions ?? []
    if (!candidateDetail || qs.length === 0) return
    const displayName = resolveCandidateName(candidateDetail.realName, candidateDetail.maskedName)
    const lines = [
      `# ${displayName}（${jobTitle || '目标岗位'}）核心面试提问单`,
      '',
      ...qs.flatMap((q, idx) => [
        `## ${idx + 1}. [${formatQuestionPriority(q.priority)} · ${q.dimensionLabel.replace(/岗位\s*Gap/gi, '岗位差距')}] ${q.question}`,
        `- **简历事实依据**：${formatDisplayText(q.targetEvidence)}`,
        ...q.followUps.map((f, fIdx) => `- **递进追问 ${fIdx + 1}**：${f}`),
        `- **评分参考**：${q.evaluationRubric}`,
        '',
      ]),
    ]
    try {
      await navigator.clipboard.writeText(lines.join('\n'))
      showToast('已复制 Markdown 格式面试提问单，可直接发给面试官')
    } catch {
      showToast('剪贴板受限，请手动选择复制')
    }
  }

  const handleSubmitInterviewFeedback = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!jobId || !candidateDetail || !canInterview) return
    if (feedbackSummary.trim().length < 5) {
      showToast('面试评价纪要至少填写 5 个字符')
      return
    }
    setIsSubmittingFeedback(true)
    try {
      await submitInterviewFeedback(
        jobId,
        candidateDetail.id,
        {
          decision: feedbackDecision,
          score: feedbackScore,
          interviewerName: feedbackInterviewer.trim() || '业务面试官',
          summary: feedbackSummary.trim(),
        },
        { roleMode: role, viewEpoch }
      )
      showToast(
        feedbackDecision === 'pass'
          ? `已记录 ${resolveCandidateName(candidateDetail.realName, candidateDetail.maskedName)} 面试通过，可发送通过通知并发起定薪 Offer`
          : '已记录面试淘汰并自动沉淀至企业人才库，便于后续岗位复捞'
      )
      setFeedbackSummary('')
      onOverrideSuccess()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存面试评价失败')
    } finally {
      setIsSubmittingFeedback(false)
    }
  }

  const handleOpenSingleInterviewResult = (result: 'pass' | 'reject') => {
    if (!jobId || !candidateDetail || role !== 'hr_admin') return
    requestOpenBatchEmailFromCopilot(result, [candidateDetail.id], {
      defaultNote: candidateDetail.interviewFeedback?.summary ?? '',
      defaultRejectStage: 'interview',
    })
  }

  const adminIsolationKey = `${activeCandidateId}-${role}-${viewEpoch}`
  const resolvedCandidateName = candidateDetail
    ? resolveCandidateName(candidateDetail.realName ?? candidateDetail.contactInfo?.realName, candidateDetail.maskedName)
    : '加载候选人核验信息…'
  const contactRealName =
    candidateDetail?.contactInfo?.realName && candidateDetail.contactInfo.realName !== '-'
      ? candidateDetail.contactInfo.realName
      : candidateDetail?.realName || '-'
  const contactPhone = candidateDetail?.contactInfo?.phone || candidateDetail?.phone || '-'
  const contactEmail = candidateDetail?.contactInfo?.email || candidateDetail?.email || '-'
  const contactWechat = candidateDetail?.contactInfo?.wechat || null
  const contactQq = candidateDetail?.contactInfo?.qq || null
  const contactHomepage = candidateDetail?.contactInfo?.homepage || null
  const questionCount = candidateDetail?.interviewQuestions?.length ?? 0

  const inspectorTabs: Array<{
    id: InspectorTab
    label: string
    badge?: string
    adminOnly?: boolean
    interviewAllowed?: boolean
  }> = [
    { id: 'evidence', label: '评估证据' },
    { id: 'questions', label: '核心面试题', badge: questionCount > 0 ? String(questionCount) : undefined },
    { id: 'interview', label: isAdmin ? '面试与定薪' : '面试评价', interviewAllowed: true },
    { id: 'override', label: '人工校准', badge: overrideDirty ? '草稿' : undefined, adminOnly: true },
  ]

  return (
    <>
      <div
        className="fixed inset-0 z-40"
        style={{ backgroundColor: 'var(--overlay-scrim)' }}
        onClick={requestClose}
        aria-hidden="true"
      />

      <aside
        role="dialog"
        aria-modal="true"
        aria-label="候选人证据核验"
        style={{ width: `min(100vw, ${effectiveDrawerWidth}px)` }}
        className={cn(
          'drawer-motion fixed inset-y-0 right-0 z-50 flex flex-col border-l border-border-subtle bg-surface shadow-drawer',
          isResizing && 'select-none'
        )}
      >
        {/* 左边缘拖拽拉伸热区（悬浮变蓝线与双箭头光标，双击恢复默认宽度） */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="左右拖拽调整核验侧边栏宽度（双击恢复默认宽度）"
          aria-valuemin={MIN_DRAWER_WIDTH}
          aria-valuemax={maxDrawerWidth}
          aria-valuenow={effectiveDrawerWidth}
          tabIndex={0}
          title="左右拖拽调整宽度 · 双击恢复默认"
          onPointerDown={handleResizePointerDown}
          onPointerMove={handleResizePointerMove}
          onPointerUp={finishResize}
          onPointerCancel={finishResize}
          onDoubleClick={handleResizeReset}
          onKeyDown={handleResizeKeyDown}
          className="group absolute inset-y-0 -left-1.5 z-30 flex w-3 cursor-col-resize touch-none items-center justify-center focus:outline-none"
        >
          <span
            aria-hidden="true"
            className={cn(
              'h-full w-[2px] rounded-full transition-colors duration-150',
              isResizing
                ? 'bg-accent'
                : 'bg-transparent group-hover:bg-accent/70 group-focus-visible:bg-accent'
            )}
          />
          <span
            aria-hidden="true"
            className={cn(
              'pointer-events-none absolute top-1/2 h-10 w-1 -translate-y-1/2 rounded-full transition-opacity duration-150',
              isResizing
                ? 'bg-accent opacity-100'
                : 'bg-ink-muted/60 opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'
            )}
          />
        </div>

        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        {/* 毛玻璃抽屉顶部栏 */}
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border-subtle bg-surface px-5 py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="tabular-nums-strict text-base font-semibold tracking-tight text-ink-primary">
              {resolvedCandidateName}
            </span>
            {candidateDetail && candidateDetail.realName && (
              <span className="rounded-full bg-elevated-muted px-2 py-0.5 font-mono text-[11px] text-ink-muted">
                {candidateDetail.maskedName}
              </span>
            )}
            {candidateDetail && (
              <>
                <Badge variant={TIER_BADGE_VARIANT[candidateDetail.tier]}>
                  {candidateDetail.tier}
                </Badge>
                {candidateDetail.statusBadge && (
                  <Badge variant={STATUS_BADGE_META[candidateDetail.statusBadge].variant}>
                    {STATUS_BADGE_META[candidateDetail.statusBadge].label}
                  </Badge>
                )}
                {candidateDetail.pipelineStage && candidateDetail.pipelineStage !== 'screened' && (
                  <Badge variant="calibrated">
                    {PIPELINE_STAGE_LABELS[candidateDetail.pipelineStage] ?? candidateDetail.pipelineStage}
                  </Badge>
                )}
                {candidateDetail.reviewTrace?.triggered && (
                  <Badge
                    variant="calibrated"
                    title={`确定性深审触发：${candidateDetail.reviewTrace.rulesHit.join(' / ')}（${candidateDetail.reviewTrace.scoreBefore ?? '-'} → ${candidateDetail.reviewTrace.scoreAfter ?? '-'}）`}
                  >
                    已深审
                  </Badge>
                )}
              </>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            {/* 窄宽模式单栏切换（拉宽至 ≥960px 自动切换双栏并排对比） */}
            {!isSplitLayout && (
              <div className="apple-segmented mr-1 flex">
                <button
                  type="button"
                  aria-selected={drawerTab === 'right'}
                  onClick={() => setDrawerTab('right')}
                  className="apple-segmented-item px-2.5 py-1 text-xs font-medium text-ink-secondary"
                >
                  核验面板
                </button>
                <button
                  type="button"
                  aria-selected={drawerTab === 'left'}
                  onClick={() => setDrawerTab('left')}
                  className="apple-segmented-item px-2.5 py-1 text-xs font-medium text-ink-secondary"
                >
                  简历原文
                </button>
              </div>
            )}

            <Button
              variant="default"
              size="sm"
              className="rounded-full"
              onClick={() => {
                if (overrideDirty) {
                  showToast('请先保存或放弃当前校准草稿。')
                  return
                }
                if (jobId && candidateDetail) {
                  setReturnToCandidate({
                    jobId,
                    candidateId: candidateDetail.id,
                    name: resolvedCandidateName,
                  })
                }
                openCopilotWithPrompt('核查 ' + formatCandidateLabel(candidateDetail?.maskedName) + '（' + resolvedCandidateName + '）的评分依据，列出原文和需要在面试中核实的问题。')
              }}
              aria-label="打开 AI 单人深挖追问"
            >
              <Bot className="h-3.5 w-3.5 text-accent" strokeWidth={1.85} aria-hidden="true" />
              <span>AI 深挖追问</span>
            </Button>

            <div className="inline-flex items-center rounded-full border border-border-subtle bg-surface p-0.5">
              <button
                type="button"
                disabled={!prevId}
                onClick={() => {
                  if (!prevId) return
                  if (overrideDirty) {
                    setDiscardDialogOpen(true)
                    return
                  }
                  openDrawer(prevId)
                }}
                aria-label="上一位候选人"
                className="inline-flex h-7 items-center gap-0.5 rounded-full px-2 text-xs text-ink-secondary transition-colors hover:bg-elevated-muted hover:text-ink-primary disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.85} aria-hidden="true" />
                <span className="hidden sm:inline">上一位</span>
              </button>
              <span className="h-3.5 w-px bg-border-subtle" aria-hidden="true" />
              <button
                type="button"
                disabled={!nextId}
                onClick={() => {
                  if (!nextId) return
                  if (overrideDirty) {
                    setDiscardDialogOpen(true)
                    return
                  }
                  openDrawer(nextId)
                }}
                aria-label="下一位候选人"
                className="inline-flex h-7 items-center gap-0.5 rounded-full px-2 text-xs text-ink-secondary transition-colors hover:bg-elevated-muted hover:text-ink-primary disabled:opacity-40"
              >
                <span className="hidden sm:inline">下一位</span>
                <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.85} aria-hidden="true" />
              </button>
            </div>

            <Button
              variant="ghost"
              size="icon"
              onClick={requestClose}
              aria-label="关闭核验抽屉"
            >
              <X className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
            </Button>
          </div>
        </header>

        {/* 主双栏区域 */}
        {isLoading ? (
          <div className="grid flex-1 gap-6 overflow-hidden p-6 lg:grid-cols-[45%_1fr]">
            <div className="space-y-4">
              <Skeleton className="h-20 w-full rounded-card" />
              <Skeleton className="h-36 w-full rounded-card" />
              <Skeleton className="h-36 w-full rounded-card" />
            </div>
            <div className="space-y-4">
              <Skeleton className="h-28 w-full rounded-card" />
              <Skeleton className="h-44 w-full rounded-card" />
              <Skeleton className="h-44 w-full rounded-card" />
            </div>
          </div>
        ) : isError || !candidateDetail ? (
          <div className="flex flex-1 items-center justify-center p-6">
            <div className="max-w-md rounded-card border border-danger-border bg-danger-bg p-6 text-danger-fg">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <ShieldAlert className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                <span>候选人核验详情加载失败</span>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed">
                {errorMessage || '暂时无法读取该候选人详情，请点击下方重新加载；若持续失败请联系系统管理员。'}
              </p>
              <Button variant="default" size="sm" className="mt-4" onClick={onRetryDetail}>
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>重新加载</span>
              </Button>
            </div>
          </div>
        ) : (
          <div
            className={cn(
              'min-h-0 flex-1',
              isSplitLayout
                ? 'grid grid-cols-[44%_1fr] divide-x divide-border-subtle overflow-hidden'
                : 'flex flex-col'
            )}
          >
            {/* 左栏 44%：高对比纸面脱敏简历正文 + 证据锚点轨道 */}
            <section
              ref={containerRef}
              data-pane-scroll="left"
              aria-label="简历原文与证据锚点"
              className={cn(
                'min-h-0 flex-1 overflow-y-auto overscroll-contain bg-canvas p-5',
                !isSplitLayout && drawerTab !== 'left' && 'hidden'
              )}
            >
              {!isSplitLayout && (
                <div className="sticky top-0 z-10 mb-3 flex items-center justify-between bg-canvas/95 py-1.5 backdrop-blur-sm">
                  <Button variant="default" size="sm" onClick={() => setDrawerTab('right')}>
                    <ArrowLeft className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>返回核验结论</span>
                  </Button>
                  <span className="font-mono text-[11px] text-ink-muted">点击片段回溯结论</span>
                </div>
              )}

              {/* 候选人真实姓名与联系信息卡片（对已登录成员直接展示，送入大模型前自动脱敏） */}
              <div
                key={adminIsolationKey}
                className="mb-4 rounded-card border border-border-subtle bg-surface p-4 shadow-card"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold text-ink-primary">
                    <UserRound className="h-4 w-4 text-ink-secondary" strokeWidth={1.85} aria-hidden="true" />
                    <span>候选人实名与联系方式</span>
                  </div>
                  <span
                    className="inline-flex items-center gap-1 rounded-full border border-border-subtle bg-canvas px-2.5 py-0.5 text-[11px] text-ink-muted"
                    title="简历正文送入外部大模型分析前已自动剥离姓名、手机、邮箱与身份证号"
                  >
                    <ShieldCheck className="h-3 w-3 text-success-solid" strokeWidth={1.85} aria-hidden="true" />
                    <span>送模已自动脱敏</span>
                  </span>
                </div>

                <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                  <div>
                    <dt className="text-[11px] text-ink-muted">真实姓名</dt>
                    <dd className="mt-0.5 font-semibold text-ink-primary">{contactRealName}</dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-ink-muted">联系电话</dt>
                    <dd className="mt-0.5 font-mono text-ink-primary">{contactPhone}</dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-[11px] text-ink-muted">电子邮箱</dt>
                    <dd className="wrap-anywhere mt-0.5 font-mono text-ink-primary">{contactEmail}</dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-[11px] text-ink-muted">学历与院校</dt>
                    <dd className="mt-0.5 text-ink-primary">
                      {safeText(candidateDetail.educationPlaintext)} · {safeText(candidateDetail.schoolPlaintext)}
                    </dd>
                  </div>
                  {contactWechat && (
                    <div>
                      <dt className="text-[11px] text-ink-muted">微信</dt>
                      <dd className="mt-0.5 font-mono text-ink-primary">{contactWechat}</dd>
                    </div>
                  )}
                  {contactQq && (
                    <div>
                      <dt className="text-[11px] text-ink-muted">QQ</dt>
                      <dd className="mt-0.5 font-mono text-ink-primary">{contactQq}</dd>
                    </div>
                  )}
                  {contactHomepage && (
                    <div className="col-span-2">
                      <dt className="text-[11px] text-ink-muted">主页</dt>
                      <dd className="wrap-anywhere mt-0.5 font-mono text-ink-primary">{contactHomepage}</dd>
                    </div>
                  )}
                </dl>
              </div>

              {/* 简历原文分节 + 证据高亮锚点 */}
              <div className="space-y-3.5">
                {candidateDetail.sanitizedResumeSections.map((section, secIdx) => (
                  <article
                    key={`${section.period}-${secIdx}`}
                    className="rounded-card border border-border-subtle bg-surface p-4 shadow-card"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2.5">
                      <h3 className="text-[13px] font-semibold text-ink-primary">{formatDisplayText(section.org)}</h3>
                      <span className="font-mono text-[11px] text-ink-muted">{section.period}</span>
                    </div>
                    <p className="wrap-anywhere mt-2.5 text-[13px] leading-relaxed text-ink-secondary">
                      {formatDisplayText(section.description)}
                    </p>

                    {section.evidences.length > 0 && (
                      <div className="mt-3 space-y-2">
                        {section.evidences.map((ev) => {
                          const isActive = activeEvidenceIndex === ev.index
                          const isPulsing = pulsingIndex === ev.index
                          return (
                            <button
                              key={ev.id}
                              ref={(el) => registerEvidenceNode(ev.index, el)}
                              type="button"
                              onClick={() => setActiveEvidenceIndex(ev.index)}
                              className={cn(
                                'evidence-rail px-3 py-2.5',
                                isActive && 'is-active',
                                isPulsing && 'is-pulsing'
                              )}
                            >
                              <div className="flex items-start gap-2">
                                <span className="evidence-badge shrink-0">{formatEvidenceTag(ev.index)}</span>
                                <span className="wrap-anywhere text-xs leading-relaxed text-ink-primary">
                                  {formatDisplayText(ev.text)}
                                </span>
                              </div>
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </section>

            {/* 右栏 56%：4 个清晰 Apple 分段 Tab */}
            <section
              aria-label="候选人核验、面试与校准面板"
              className={cn(
                'flex min-h-0 flex-1 flex-col bg-surface',
                !isSplitLayout && drawerTab !== 'right' && 'hidden'
              )}
            >
              {/* 顶部摘要 + Apple 分段 Tab 条 */}
              <div className="shrink-0 space-y-4 border-b border-border-subtle bg-surface/95 px-6 py-4">
                {/* 精简总分与四维指标栏 */}
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex items-baseline gap-3">
                    <span className="tabular-nums-strict text-4xl font-semibold leading-none tracking-tight text-ink-primary">
                      {fmtScore.format(effectiveScore(candidateDetail))}
                    </span>
                    <div className="text-xs text-ink-muted">
                      <div>
                        AI 初评 {fmtScore.format(candidateDetail.aiScore)}
                        {candidateDetail.modelMode === '3M' ? ` · ${formatModelMode(candidateDetail.modelMode)}` : ''}
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-4 gap-2">
                    {(
                      [
                        [DIMENSION_LABELS.skill, candidateDetail.dimensionScores.skill],
                        [DIMENSION_LABELS.project, candidateDetail.dimensionScores.project],
                        [DIMENSION_LABELS.experience, candidateDetail.dimensionScores.experience],
                        [DIMENSION_LABELS.education, candidateDetail.dimensionScores.education],
                      ] as const
                    ).map(([label, val]) => (
                      <div
                        key={label}
                        className="rounded-control border border-border-subtle bg-canvas px-3 py-1.5 text-center"
                      >
                        <div className="text-[10px] text-ink-muted">{label}</div>
                        <div className="tabular-nums-strict mt-0.5 text-xs font-semibold text-ink-primary">
                          {fmtScore.format(val)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* 分段控制器 */}
                <div role="tablist" aria-label="核验右栏功能分段" className="apple-segmented inline-flex flex-wrap gap-0.5">
                  {inspectorTabs
                    .filter((t) => (!t.adminOnly || isAdmin) && (!t.interviewAllowed || canInterview))
                    .map((tab) => {
                      const selected = rightTab === tab.id
                      return (
                        <button
                          key={tab.id}
                          role="tab"
                          type="button"
                          data-testid={`drawer-tab-${tab.id}`}
                          aria-selected={selected}
                          onClick={() => setRightTab(tab.id)}
                          className={cn(
                            'apple-segmented-item inline-flex min-h-[30px] items-center gap-1.5 px-3.5 py-1 text-xs font-medium',
                            selected ? 'text-ink-primary font-semibold' : 'text-ink-secondary hover:text-ink-primary'
                          )}
                        >
                          <span>{tab.label}</span>
                          {tab.badge && (
                            <span className="rounded-full bg-accent-soft px-1.5 py-0 font-mono text-[10px] font-semibold text-accent">
                              {tab.badge}
                            </span>
                          )}
                        </button>
                      )
                    })}
                </div>
              </div>

              {/* 分段内容滚动区 */}
              <div className="flex-1 overflow-y-auto overscroll-contain p-6">
                <div className="mx-auto max-w-[660px] space-y-4">
                  {/* 安全告警横幅（跨 Tab 始终顶部提示，确保风控不可忽略） */}
                  {candidateDetail.hasPromptInjection && (
                    <div className="rounded-card border border-danger-border bg-danger-bg p-4 text-danger-fg">
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        <ShieldAlert className="h-4 w-4 shrink-0" strokeWidth={1.85} aria-hidden="true" />
                        <span>检测到疑似诱导评分指令，已自动拦截并剥离</span>
                      </div>
                      {candidateDetail.payloadSanitizedDiff && (
                        <div className="mt-2">
                          <button
                            type="button"
                            onClick={() => setShowPayloadDiff((v) => !v)}
                            className="inline-flex items-center gap-1 text-xs font-semibold underline underline-offset-2"
                          >
                            <FileCode2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                            <span>{showPayloadDiff ? '收起拦截原文对比' : '查看拦截原文对比'}</span>
                          </button>
                          {showPayloadDiff && (
                            <pre className="wrap-anywhere mt-2 overflow-x-auto whitespace-pre-wrap rounded-control border border-danger-border bg-surface p-3 font-mono text-[11px] text-ink-primary">
                              {candidateDetail.payloadSanitizedDiff}
                            </pre>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {candidateDetail.knockoutFailed && (
                    <div className="flex items-center gap-2 rounded-card border border-danger-border bg-danger-bg px-4 py-3 text-xs font-semibold text-danger-fg">
                      <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.85} aria-hidden="true" />
                      <span>未通过岗位硬门槛淘汰规则（总分强制封顶 ≤ 50 分），仅 HR 管理员高风险确认后可覆写。</span>
                    </div>
                  )}

                  {/* ==================== TAB 1：评估证据与三模型明细 ==================== */}
                  {rightTab === 'evidence' && (
                    <div className="space-y-4">
                      <div className="rounded-card border border-border-subtle bg-canvas/70 p-4">
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold text-ink-primary">
                          <CheckCircle2 className="h-4 w-4 text-success-solid" strokeWidth={1.85} aria-hidden="true" />
                          <span>核心匹配理由与原文证据索引</span>
                        </h3>
                        <ul className="mt-3 space-y-2.5">
                          {candidateDetail.recommendReasons.map((reason) => (
                            <li
                              key={reason.index}
                              className="flex items-start gap-2.5 text-[13px] leading-relaxed"
                            >
                              <button
                                type="button"
                                aria-pressed={activeEvidenceIndex === reason.evidenceIndex}
                                onClick={() => handleEvidenceJump(reason.evidenceIndex)}
                                className="evidence-badge mt-0.5 shrink-0"
                              >
                                {formatEvidenceTag(reason.evidenceIndex)}
                              </button>
                              <span
                                className={cn(
                                  'wrap-anywhere text-ink-primary',
                                  reason.clearedByVerification && 'text-ink-muted line-through'
                                )}
                              >
                                {formatDisplayText(reason.text)}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </div>

                      {candidateDetail.riskPoints.length > 0 && (
                        <div className="rounded-card border border-warning-border bg-warning-bg/55 p-4">
                          <h3 className="flex items-center gap-1.5 text-xs font-semibold text-warning-fg">
                            <AlertTriangle className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                            <span>待核查风险与岗位差距</span>
                          </h3>
                          <ul className="mt-2.5 list-disc space-y-1.5 pl-5 text-[13px] leading-relaxed text-ink-primary">
                            {candidateDetail.riskPoints.map((risk, idx) => (
                              <li key={idx} className="wrap-anywhere">
                                {formatDisplayText(risk)}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {candidateDetail.modelDisagreements &&
                        candidateDetail.modelDisagreements.length > 0 && (
                          <details className="rounded-card border border-border-subtle bg-canvas/70 p-4">
                            <summary className="cursor-pointer text-xs font-semibold text-ink-primary">
                              查看多模型复核打分明细（{candidateDetail.modelDisagreements.length} 个模型）
                            </summary>
                            <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                              {candidateDetail.modelDisagreements.map((m) => {
                                const hasSlash = m.model.includes('/')
                                const [provider, modelName] = hasSlash
                                  ? [m.model.split('/')[0], m.model.split('/').slice(1).join('/')]
                                  : ['', m.model]
                                const providerTag =
                                  provider === 'modelscope'
                                    ? '魔搭社区'
                                    : provider === 'teleai'
                                      ? '天翼AI'
                                      : provider === 'dashscope'
                                        ? '阿里云百炼'
                                        : provider || '云端模型'
                                return (
                                  <div
                                    key={m.model}
                                    title={m.model}
                                    className="rounded-control border border-border-subtle bg-surface p-3"
                                  >
                                    <div className="text-[10px] font-medium text-ink-muted">{providerTag}</div>
                                    <div className="mt-0.5 break-all font-mono text-[11px] font-medium text-ink-secondary">
                                      {modelName}
                                    </div>
                                    <div className="tabular-nums-strict mt-1.5 text-lg font-semibold text-ink-primary">
                                      {fmtScore.format(m.score)}
                                    </div>
                                  </div>
                                )
                              })}
                            </div>
                          </details>
                        )}
                    </div>
                  )}

                  {/* ==================== TAB 2：AI 深度 P0 面试题 ==================== */}
                  {rightTab === 'questions' && (
                    <div className="space-y-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <MessageSquareText className="h-4 w-4 text-accent" aria-hidden="true" />
                          <h3 className="text-sm font-semibold text-ink-primary">
                            核心必问面试题（{questionCount} 题）
                          </h3>
                        </div>
                        <div className="flex items-center gap-2">
                          {questionCount > 0 && (
                            <Button
                              type="button"
                              variant="default"
                              size="sm"
                              className="rounded-full"
                              onClick={() => void handleCopyInterviewSheet()}
                            >
                              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>复制提问单</span>
                            </Button>
                          )}
                          {canInterview && (
                            <Button
                              type="button"
                              variant="primary"
                              size="sm"
                              className="rounded-full"
                              loading={isGeneratingQuestions}
                              onClick={() => void handleGenerateP0Questions()}
                            >
                              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>{questionCount > 0 ? 'AI 重新生成' : 'AI 生成 5 道必问题'}</span>
                            </Button>
                          )}
                        </div>
                      </div>

                      {questionCount === 0 ? (
                        <div className="rounded-card border border-dashed border-border-control bg-canvas/60 p-8 text-center">
                          <p className="text-xs font-medium text-ink-primary">暂未生成该候选人的深度面试题</p>
                          <p className="mt-1 text-xs text-ink-muted">
                            HR 管理员点击右上角按钮，即可基于脱敏简历与岗位差距自动生成 5 道带追问与评分参考的核心面试题。
                          </p>
                        </div>
                      ) : (
                        <div className="space-y-2.5">
                          {candidateDetail.interviewQuestions!.map((q, idx) => (
                            <details
                              key={q.id}
                              open={idx === 0}
                              className="rounded-card border border-border-subtle bg-canvas/65 p-4 text-xs"
                            >
                              <summary className="cursor-pointer list-none font-semibold text-ink-primary">
                                <div className="flex flex-wrap items-center gap-2">
                                  <Badge variant="danger">{formatQuestionPriority(q.priority)}</Badge>
                                  <Badge variant="calibrated">{q.dimensionLabel.replace(/岗位\s*Gap/gi, '岗位差距')}</Badge>
                                  <span className="text-[13px] leading-snug">{q.question}</span>
                                </div>
                              </summary>
                              <div className="mt-3 space-y-2 border-t border-border-subtle pt-3 text-xs text-ink-secondary">
                                <div>
                                  <strong className="text-ink-primary">简历事实依据：</strong>
                                  {formatDisplayText(q.targetEvidence)}
                                </div>
                                {q.followUps.length > 0 && (
                                  <div>
                                    <strong className="text-ink-primary">防背模板递进追问：</strong>
                                    <ul className="mt-1 list-disc space-y-1 pl-4">
                                      {q.followUps.map((f, fIdx) => (
                                        <li key={fIdx}>{f}</li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                <div className="rounded-control border border-border-subtle bg-surface px-3 py-2 text-ink-secondary">
                                  <strong className="text-ink-primary">高分信号与风险红旗：</strong>
                                  {q.evaluationRubric}
                                </div>
                              </div>
                            </details>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* ==================== TAB 3：面试评价（面试官与 HR）、发信与定薪（仅 HR） ==================== */}
                  {rightTab === 'interview' && canInterview && (
                    <div className="space-y-4 text-xs">
                      {candidateDetail.interviewSchedule && (
                        <div className="rounded-card border border-calibrated-border bg-accent-soft/65 px-4 py-3 text-xs text-ink-primary">
                          <div className="font-semibold text-calibrated-fg">最近腾讯会议约面日程</div>
                          <div className="mt-1 text-ink-secondary">
                            {candidateDetail.interviewSchedule.scheduledAt} · 面试官：{candidateDetail.interviewSchedule.interviewerName}
                            {candidateDetail.interviewSchedule.meetingCode
                              ? ` · 会议号 ${candidateDetail.interviewSchedule.meetingCode}`
                              : ''}
                          </div>
                        </div>
                      )}

                      {candidateDetail.interviewFeedback && (
                        <div className="rounded-card border border-success-border bg-success-bg/55 px-4 py-3 text-xs text-ink-primary">
                          <div className="font-semibold text-success-fg">
                            已录入面试结论：
                            {candidateDetail.interviewFeedback.decision === 'pass'
                              ? '面试通过'
                              : '面试淘汰（已自动沉淀人才库）'}
                            （{candidateDetail.interviewFeedback.score} 分 ·{' '}
                            {candidateDetail.interviewFeedback.interviewerName}）
                          </div>
                          <p className="mt-1 text-ink-secondary">
                            {candidateDetail.interviewFeedback.summary}
                          </p>
                        </div>
                      )}

                      <form
                        onSubmit={handleSubmitInterviewFeedback}
                        className="space-y-3.5 rounded-card border border-border-subtle bg-canvas/70 p-4"
                      >
                        <h3 className="text-xs font-semibold text-ink-primary">录入面后评价与流转结论</h3>

                        <div className="grid gap-3 sm:grid-cols-3">
                          <div className="flex gap-1.5">
                            <button
                              type="button"
                              onClick={() => setFeedbackDecision('pass')}
                              className={cn(
                                'min-h-[34px] flex-1 rounded-control border text-xs font-medium transition-colors',
                                feedbackDecision === 'pass'
                                  ? 'border-success-border bg-success-bg text-success-fg font-semibold'
                                  : 'border-border-control bg-surface text-ink-secondary'
                              )}
                            >
                              面试通过
                            </button>
                            <button
                              type="button"
                              onClick={() => setFeedbackDecision('reject')}
                              className={cn(
                                'min-h-[34px] flex-1 rounded-control border text-xs font-medium transition-colors',
                                feedbackDecision === 'reject'
                                  ? 'border-danger-border bg-danger-bg text-danger-fg font-semibold'
                                  : 'border-border-control bg-surface text-ink-secondary'
                              )}
                            >
                              淘汰入库
                            </button>
                          </div>
                          <input
                            type="number"
                            min={1}
                            max={100}
                            value={feedbackScore}
                            onChange={(e) => setFeedbackScore(Number(e.target.value) || 80)}
                            aria-label="面试评分"
                            placeholder="面试评分 (1-100)"
                            className="apple-input min-h-[34px] px-3 text-xs"
                          />
                          <input
                            type="text"
                            value={feedbackInterviewer}
                            onChange={(e) => setFeedbackInterviewer(e.target.value)}
                            aria-label="面试官姓名"
                            placeholder="面试官姓名"
                            className="apple-input min-h-[34px] px-3 text-xs"
                          />
                        </div>

                        <textarea
                          rows={3}
                          value={feedbackSummary}
                          onChange={(e) => setFeedbackSummary(e.target.value)}
                          placeholder="填写面后评价纪要（至少 5 字，记录亮点、项目核验结果与结论理由）…"
                          className="apple-input w-full p-3 text-xs placeholder:text-ink-muted"
                        />

                        <div className="flex justify-end">
                          <Button type="submit" variant="primary" size="sm" loading={isSubmittingFeedback}>
                            保存面试结论
                          </Button>
                        </div>
                      </form>

                      {/* 面后动作卡片（仅 HR 管理员可执行外发邮件与发起定薪，发信统一先预览确认） */}
                      {isAdmin && (
                      <div className="rounded-card border border-border-subtle bg-canvas/70 p-4">
                        <div className="mb-3 text-xs font-semibold text-ink-primary">
                          后续推进动作（外发邮件前将打开模板预览确认）
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Button
                            type="button"
                            variant="default"
                            size="sm"
                            className="rounded-full"
                            onClick={() => handleOpenSingleInterviewResult('pass')}
                          >
                            <Mail className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>起草面试通过邮件</span>
                          </Button>
                          <Button
                            type="button"
                            variant="default"
                            size="sm"
                            className="rounded-full"
                            onClick={() => handleOpenSingleInterviewResult('reject')}
                          >
                            <Mail className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>起草面试婉拒邮件</span>
                          </Button>
                          <Button
                            type="button"
                            variant="primary"
                            size="sm"
                            className="rounded-full"
                            onClick={() => {
                              if (!jobId) return
                              openOfferDraftForCandidate({
                                jobId,
                                candidateId: candidateDetail.id,
                                candidateCode: candidateDetail.maskedName,
                                realName: candidateDetail.realName ?? candidateDetail.contactInfo?.realName ?? null,
                                jobTitle,
                              })
                            }}
                          >
                            <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>录用定薪并发起 Offer 审批</span>
                          </Button>
                        </div>
                      </div>
                      )}
                    </div>
                  )}

                  {/* ==================== TAB 4：HR 人工复核与分数校准（仅 HR） ==================== */}
                  {rightTab === 'override' && isAdmin && (
                    <form
                      key={adminIsolationKey}
                      onSubmit={handleSubmitOverride}
                      className="space-y-4 rounded-card border border-border-subtle bg-canvas/70 p-5"
                    >
                      <div className="flex items-center justify-between">
                        <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-primary">
                          <SlidersHorizontal className="h-4 w-4 text-accent" aria-hidden="true" />
                          <span>人工复核与分数校准</span>
                        </h3>
                        {candidateDetail.overrideScore !== null && candidateDetail.overrideScore !== undefined && (
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            loading={isResettingOverride}
                            onClick={() => void handleResetOverride()}
                            className="text-xs text-ink-secondary hover:text-ink-primary"
                          >
                            撤回改判，恢复 AI 初评（{fmtScore.format(candidateDetail.aiScore)} 分）
                          </Button>
                        )}
                      </div>

                      {conflictAlert && (
                        <div className="rounded-control border border-danger-border bg-danger-bg p-3 text-xs text-danger-fg">
                          {conflictAlert}
                        </div>
                      )}

                      {formError && (
                        <div className="rounded-control border border-danger-border bg-danger-bg p-3 text-xs text-danger-fg">
                          {formError}
                        </div>
                      )}

                      <div className="grid gap-4 sm:grid-cols-2">
                        <div>
                          <label
                            htmlFor="override-score"
                            className="mb-1.5 block text-xs font-medium text-ink-secondary"
                          >
                            校准得分 (0 - 100)
                          </label>
                          <input
                            id="override-score"
                            type="number"
                            min={0}
                            max={100}
                            step={0.5}
                            value={scoreInput}
                            onChange={(e) => {
                              setScoreInput(e.target.value)
                              setOverrideDirty(true)
                            }}
                            className="apple-input tabular-nums-strict min-h-[38px] w-full px-3 text-sm font-semibold"
                          />
                        </div>

                        <div>
                          <span className="mb-1.5 block text-xs font-medium text-ink-secondary">
                            校准推荐结论
                          </span>
                          <div className="grid grid-cols-3 gap-1.5">
                            {TIER_OPTIONS.map((opt) => (
                              <button
                                key={opt}
                                type="button"
                                onClick={() => {
                                  setTierInput(opt)
                                  setOverrideDirty(true)
                                }}
                                className={cn(
                                  'min-h-[38px] rounded-control border text-xs font-medium transition-colors',
                                  tierInput === opt
                                    ? 'border-accent bg-accent-soft text-calibrated-fg font-semibold'
                                    : 'border-border-control bg-surface text-ink-secondary hover:bg-surface-hover'
                                )}
                              >
                                {opt}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div>
                        <label
                          htmlFor="override-reason"
                          className="mb-1.5 block text-xs font-medium text-ink-secondary"
                        >
                          校准理由（必填，至少 5 个有效字符，永久写入只追加审计日志）
                        </label>
                        <textarea
                          id="override-reason"
                          rows={3}
                          value={reasonInput}
                          onChange={(e) => {
                            setReasonInput(e.target.value)
                            setOverrideDirty(true)
                          }}
                          placeholder="请说明调整得分或推荐等级的关键证据依据…"
                          className="apple-input w-full p-3 text-xs placeholder:text-ink-muted"
                        />
                      </div>

                      {(candidateDetail.hasPromptInjection || candidateDetail.knockoutFailed) && (
                        <label className="flex cursor-pointer items-start gap-2.5 rounded-control border border-danger-border bg-danger-bg p-3 text-xs text-danger-fg">
                          <input
                            type="checkbox"
                            checked={highRiskAck}
                            onChange={(e) => {
                              setHighRiskAck(e.target.checked)
                              setOverrideDirty(true)
                            }}
                            className="mt-0.5 h-4 w-4 accent-danger-solid"
                          />
                          <span>
                            我已核实该候选人触发的高危安全告警 / 硬门槛拦截，确认由人工承担复核校准责任。
                          </span>
                        </label>
                      )}

                      <div className="flex items-center justify-end gap-2 pt-1">
                        {overrideDirty && (
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => {
                              setScoreInput(String(effectiveScore(candidateDetail)))
                              setTierInput(candidateDetail.tier)
                              setReasonInput('')
                              setHighRiskAck(false)
                              setOverrideDirty(false)
                              setFormError(null)
                            }}
                          >
                            重置草稿
                          </Button>
                        )}
                        <Button type="submit" variant="primary" loading={isSubmittingOverride}>
                          提交人工校准并重排
                        </Button>
                      </div>
                    </form>
                  )}
                </div>
              </div>
            </section>
          </div>
        )}
        </div>
      </aside>

      <Dialog open={discardDialogOpen} onOpenChange={setDiscardDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>放弃尚未提交的人工校准草稿？</DialogTitle>
            <DialogDescription>
              您修改了校准分数或理由但尚未点击「提交人工校准并重排」，关闭抽屉将丢失当前草稿内容。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDiscardDialogOpen(false)}>
              继续编辑
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                setDiscardDialogOpen(false)
                setOverrideDirty(false)
                closeDrawer()
              }}
            >
              放弃草稿并关闭
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
