import * as React from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Eye,
  FileCode2,
  Lock,
  RefreshCw,
  ShieldAlert,
  Unlock,
  X,
} from 'lucide-react'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { ApiError } from '@/api/client'
import { submitScoreOverride, unlockCandidatePii } from '@/api/hirejudge'
import type {
  CandidateDetail,
  RecommendationTier,
  UnmaskedPiiPayload,
} from '@/types/hirejudge'
import { useEvidenceScroll } from '@/hooks/use-evidence-scroll'
import {
  effectiveScore,
  fmtScore,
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

const TIER_OPTIONS: RecommendationTier[] = ['强烈推荐', '建议复核', '不予推荐']

export function VerifyDrawer({
  jobId,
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
    viewEpoch,
    activeCandidateId,
    activeEvidenceIndex,
    drawerTab,
    overrideDirty,
    closeDrawer,
    openDrawer,
    setActiveEvidenceIndex,
    setDrawerTab,
    setOverrideDirty,
    showToast,
  } = useWorkbenchStore()

  const { containerRef, registerEvidenceNode, pulsingIndex, scrollToEvidence } =
    useEvidenceScroll()

  const [unmaskedPii, setUnmaskedPii] = React.useState<UnmaskedPiiPayload | null>(null)
  const [isUnlockingPii, setIsUnlockingPii] = React.useState(false)
  const [showPayloadDiff, setShowPayloadDiff] = React.useState(false)

  // 人工校准表单状态
  const [scoreInput, setScoreInput] = React.useState('')
  const [tierInput, setTierInput] = React.useState<RecommendationTier>('建议复核')
  const [reasonInput, setReasonInput] = React.useState('')
  const [highRiskAck, setHighRiskAck] = React.useState(false)
  const [formError, setFormError] = React.useState<string | null>(null)
  const [conflictAlert, setConflictAlert] = React.useState<string | null>(null)
  const [isSubmittingOverride, setIsSubmittingOverride] = React.useState(false)
  const [discardDialogOpen, setDiscardDialogOpen] = React.useState(false)

  // 视角或候选人切换时，强制销毁组件内解敏 PII 状态并重置未污染表单
  React.useEffect(() => {
    setUnmaskedPii(null)
    setShowPayloadDiff(false)
    setFormError(null)
    setConflictAlert(null)
  }, [activeCandidateId, role, viewEpoch])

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
  }, [candidateDetail?.id, candidateDetail?.aiScore, candidateDetail?.overrideScore, candidateDetail?.tier, setOverrideDirty])

  // 响应键盘 1/2/3 快捷键快捷打标（仅 HR 管理员且非禁用）
  React.useEffect(() => {
    if (!presetTierRequest || role !== 'hr_admin' || !candidateDetail) return
    setTierInput(presetTierRequest.tier)
    if (typeof presetTierRequest.score === 'number') {
      setScoreInput(String(presetTierRequest.score))
    }
    setOverrideDirty(true)
    showToast(`已预选推荐等级「${presetTierRequest.tier}」，请补充校准理由后提交`)
  }, [presetTierRequest, role, candidateDetail, setOverrideDirty, showToast])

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
  }, [activeEvidenceIndex, candidateDetail, scrollToEvidence, showToast])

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

  const handleUnlockPii = async () => {
    if (!jobId || !candidateDetail || role !== 'hr_admin') return
    setIsUnlockingPii(true)
    try {
      const data = await unlockCandidatePii(jobId, candidateDetail.id, {
        roleMode: role,
        viewEpoch,
      })
      // 再次检查异步返回时角色未被切回盲筛
      if (useWorkbenchStore.getState().role !== 'hr_admin') {
        setUnmaskedPii(null)
        return
      }
      setUnmaskedPii(data)
      showToast('已解敏并记入审计日志；切回盲筛模式将毫秒级销毁该明文态')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '解密候选人 PII 失败')
    } finally {
      setIsUnlockingPii(false)
    }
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
        },
        { roleMode: role, viewEpoch }
      )
      setOverrideDirty(false)
      showToast(`已提交 ${candidateDetail.maskedName} 的人工校准评分`)
      onOverrideSuccess()
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setConflictAlert(
          '后台记录已被其他评审更新（HTTP 409 并发冲突）。您的表单草稿已保留，请刷新比对后重试。'
        )
      } else {
        setFormError(err instanceof Error ? err.message : '提交人工校准失败')
      }
    } finally {
      setIsSubmittingOverride(false)
    }
  }

  const adminIsolationKey = `${activeCandidateId}-${role}-${viewEpoch}`
  const isAdmin = role === 'hr_admin'
  const showSensitivePii = isAdmin && unmaskedPii && unmaskedPii.candidateId === activeCandidateId

  return (
    <>
      {/* 右侧 80vw 遮罩背景 */}
      <div
        className="fixed inset-0 z-40 backdrop-blur-[1px]"
        style={{ backgroundColor: 'var(--overlay-scrim)' }}
        onClick={requestClose}
        aria-hidden="true"
      />

      {/* Drawer B 主容器 */}
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="候选人双栏证据核验抽屉"
        className="drawer-motion fixed inset-y-0 right-0 z-50 flex w-[80vw] max-w-[92vw] flex-col border-l border-border-control bg-surface shadow-drawer max-sm:w-screen max-sm:max-w-full"
      >
        {/* 抽屉顶部栏 */}
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border-subtle bg-elevated px-5 py-3">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="tabular-nums-strict text-[15px] font-bold text-ink-primary">
              {candidateDetail?.maskedName ?? '加载候选人核验信息...'}
            </span>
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
              </>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            {/* 窄屏 <820px 单栏 Tab 切换 */}
            <div className="mr-2 flex rounded-control border border-border-subtle bg-canvas p-0.5 md:hidden">
              <button
                type="button"
                onClick={() => setDrawerTab('right')}
                className={cn(
                  'rounded-[4px] px-2.5 py-1 text-xs font-medium',
                  drawerTab === 'right'
                    ? 'bg-surface text-ink-primary shadow-card'
                    : 'text-ink-secondary'
                )}
              >
                核验结论
              </button>
              <button
                type="button"
                onClick={() => setDrawerTab('left')}
                className={cn(
                  'rounded-[4px] px-2.5 py-1 text-xs font-medium',
                  drawerTab === 'left'
                    ? 'bg-surface text-ink-primary shadow-card'
                    : 'text-ink-secondary'
                )}
              >
                简历原文
              </button>
            </div>

            <Button
              variant="default"
              size="sm"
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
            >
              <ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span className="hidden sm:inline">上一位</span>
            </Button>

            <Button
              variant="default"
              size="sm"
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
            >
              <span className="hidden sm:inline">下一位</span>
              <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            </Button>

            <Button
              variant="ghost"
              size="icon"
              onClick={requestClose}
              aria-label="关闭核验抽屉"
            >
              <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            </Button>
          </div>
        </header>

        {/* 抽屉主内容区 */}
        {isLoading ? (
          <div className="grid flex-1 gap-4 overflow-hidden p-5 lg:grid-cols-[44%_1fr]">
            <div className="space-y-3">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-32 w-full" />
              <Skeleton className="h-32 w-full" />
            </div>
            <div className="space-y-3">
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-40 w-full" />
              <Skeleton className="h-40 w-full" />
            </div>
          </div>
        ) : isError || !candidateDetail ? (
          <div className="flex flex-1 items-center justify-center p-6">
            <div className="max-w-md rounded-card border border-danger-border bg-danger-bg p-5 text-danger-fg">
              <div className="flex items-center gap-2 text-sm font-bold">
                <ShieldAlert className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>候选人核验详情加载失败</span>
              </div>
              <p className="mt-1.5 text-xs leading-relaxed">
                {errorMessage || '未能读取该候选人详情接口响应，请确认 FastAPI 服务正常运行。'}
              </p>
              <Button variant="default" size="sm" className="mt-3" onClick={onRetryDetail}>
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>重新加载</span>
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col md:flex-row">
            {/* 左栏：脱敏/解敏简历原文 + 证据锚点轨道 (Desktop 44%, Tablet top 44%, <820px tab) */}
            <section
              ref={containerRef}
              data-pane-scroll="left"
              aria-label="简历原文与证据锚点"
              className={cn(
                'min-h-0 overflow-y-auto overscroll-contain border-border-subtle bg-canvas p-4 md:w-[44%] md:border-r',
                drawerTab !== 'left' && 'hidden md:block'
              )}
            >
              {/* 窄屏顶部粘性返回按钮 */}
              <div className="sticky top-0 z-10 mb-3 flex items-center justify-between bg-canvas/95 py-1.5 backdrop-blur-sm md:hidden">
                <Button
                  variant="default"
                  size="sm"
                  onClick={() => setDrawerTab('right')}
                >
                  <ArrowLeft className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>返回核验结论</span>
                </Button>
                <span className="font-mono text-xs text-ink-muted">
                  点击片段可回溯对应结论
                </span>
              </div>

              {/* 身份脱敏/解敏信息插槽（绑定 role + viewEpoch 物理隔离 key） */}
              <div
                key={adminIsolationKey}
                className="mb-4 rounded-card border border-border-subtle bg-surface p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-bold text-ink-primary">
                    {showSensitivePii ? (
                      <Eye className="h-4 w-4 text-admin-fg" strokeWidth={1.75} aria-hidden="true" />
                    ) : (
                      <Lock className="h-4 w-4 text-blind-fg" strokeWidth={1.75} aria-hidden="true" />
                    )}
                    <span>
                      {showSensitivePii ? '已解敏真实身份（审计记录中）' : '盲筛隐私保护槽位'}
                    </span>
                  </div>

                  {isAdmin && !showSensitivePii && (
                    <Button
                      variant="default"
                      size="sm"
                      loading={isUnlockingPii}
                      onClick={() => void handleUnlockPii()}
                    >
                      <Unlock className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                      <span>解敏查看 PII</span>
                    </Button>
                  )}
                </div>

                {showSensitivePii ? (
                  <dl className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
                    <div>
                      <dt className="text-ink-muted">真实姓名</dt>
                      <dd className="font-semibold text-ink-primary">{unmaskedPii.realName}</dd>
                    </div>
                    <div>
                      <dt className="text-ink-muted">联系电话</dt>
                      <dd className="font-mono text-ink-primary">{unmaskedPii.phone}</dd>
                    </div>
                    <div className="col-span-2">
                      <dt className="text-ink-muted">电子邮箱</dt>
                      <dd className="wrap-anywhere font-mono text-ink-primary">
                        {unmaskedPii.email}
                      </dd>
                    </div>
                    {unmaskedPii.wechat && (
                      <div>
                        <dt className="text-ink-muted">微信</dt>
                        <dd className="font-mono text-ink-primary">{unmaskedPii.wechat}</dd>
                      </div>
                    )}
                    {unmaskedPii.homepage && (
                      <div>
                        <dt className="text-ink-muted">主页</dt>
                        <dd className="wrap-anywhere font-mono text-ink-primary">
                          {unmaskedPii.homepage}
                        </dd>
                      </div>
                    )}
                  </dl>
                ) : (
                  <div className="mt-2 space-y-1 text-xs text-ink-secondary">
                    <div>学历与院校：{safeText(candidateDetail.educationPlaintext)}</div>
                    <div className="font-mono text-[11px] text-ink-muted">
                      联系方式占位：手机号 [已脱敏] · 邮箱 [已脱敏] · 头像 [已剥离]
                    </div>
                  </div>
                )}
              </div>

              {/* 结构化简历原文段落 + 证据锚点 */}
              <div className="space-y-3">
                {candidateDetail.sanitizedResumeSections.map((section, secIdx) => (
                  <article
                    key={`${section.period}-${secIdx}`}
                    className="rounded-card border border-border-subtle bg-surface p-3.5"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
                      <h3 className="text-[13px] font-bold text-ink-primary">{section.org}</h3>
                      <span className="font-mono text-[11px] text-ink-muted">
                        {section.period}
                      </span>
                    </div>
                    <p className="wrap-anywhere mt-2 text-xs leading-relaxed text-ink-secondary">
                      {section.description}
                    </p>

                    {section.evidences.length > 0 && (
                      <div className="mt-2.5 space-y-2">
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
                                'evidence-rail px-3 py-2',
                                isActive && 'is-active',
                                isPulsing && 'is-pulsing'
                              )}
                            >
                              <div className="flex items-start gap-2">
                                <span className="evidence-badge shrink-0">
                                  E{ev.index}
                                </span>
                                <span className="wrap-anywhere text-xs leading-relaxed text-ink-primary">
                                  {ev.text}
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

            {/* 右栏：AI 研判结论 + 模型分歧 + 人工校准面板 */}
            <section
              aria-label="AI 评估结论与人工校准"
              className={cn(
                'min-h-0 flex-1 overflow-y-auto overscroll-contain bg-surface p-5',
                drawerTab !== 'right' && 'hidden md:block'
              )}
            >
              <div className="mx-auto max-w-[640px] space-y-4">
                {/* 注入告警与硬门槛提示 */}
                {candidateDetail.hasPromptInjection && (
                  <div className="rounded-card border border-danger-border bg-danger-bg p-3.5 text-danger-fg">
                    <div className="flex items-center gap-2 text-xs font-bold">
                      <ShieldAlert className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                      <span>检测到疑似 Prompt 注入指令，已自动拦截并剥离</span>
                    </div>
                    {isAdmin && candidateDetail.payloadSanitizedDiff && (
                      <div className="mt-2">
                        <button
                          type="button"
                          onClick={() => setShowPayloadDiff((v) => !v)}
                          className="inline-flex items-center gap-1 text-xs font-semibold underline underline-offset-2"
                        >
                          <FileCode2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                          <span>{showPayloadDiff ? '收起清洗前 Diff' : '查看清洗前 Payload Diff'}</span>
                        </button>
                        {showPayloadDiff && (
                          <pre className="wrap-anywhere mt-2 overflow-x-auto whitespace-pre-wrap rounded-control border border-danger-border bg-surface p-2.5 font-mono text-[11px] text-ink-primary">
                            {candidateDetail.payloadSanitizedDiff}
                          </pre>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {candidateDetail.knockoutFailed && (
                  <div className="flex items-center gap-2 rounded-card border border-danger-border bg-danger-bg px-3.5 py-2.5 text-xs font-semibold text-danger-fg">
                    <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                    <span>未通过岗位硬门槛淘汰规则，仅 HR 管理员确认高风险后可强行复核放行。</span>
                  </div>
                )}

                {/* 核心分值与四维得分 Bento 卡片 */}
                <div className="rounded-card border border-border-subtle bg-canvas p-4">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <div>
                      <div className="text-xs font-medium text-ink-secondary">当前生效总分</div>
                      <div className="tabular-nums-strict mt-0.5 text-3xl font-bold text-ink-primary">
                        {fmtScore.format(effectiveScore(candidateDetail))}
                      </div>
                    </div>
                    <div className="text-right text-xs text-ink-secondary">
                      <div>AI 初评分：{fmtScore.format(candidateDetail.aiScore)}</div>
                      <div>评估模式：{candidateDetail.modelMode}</div>
                    </div>
                  </div>

                  <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    {(
                      [
                        ['专业能力', candidateDetail.dimensionScores.skill],
                        ['项目与业绩', candidateDetail.dimensionScores.project],
                        ['工作经验', candidateDetail.dimensionScores.experience],
                        ['教育背景', candidateDetail.dimensionScores.education],
                      ] as const
                    ).map(([label, val]) => (
                      <div
                        key={label}
                        className="rounded-control border border-border-subtle bg-surface px-2.5 py-2"
                      >
                        <div className="text-[11px] text-ink-muted">{label}</div>
                        <div className="tabular-nums-strict mt-0.5 text-sm font-bold text-ink-primary">
                          {fmtScore.format(val)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* 双卡研判理由 + 风险提示 */}
                <div className="grid gap-3">
                  <div className="rounded-card border border-border-subtle bg-surface p-4">
                    <h3 className="flex items-center gap-1.5 text-xs font-bold text-ink-primary">
                      <CheckCircle2
                        className="h-4 w-4 text-success-fg"
                        strokeWidth={1.75}
                        aria-hidden="true"
                      />
                      <span>核心匹配理由与证据索引</span>
                    </h3>
                    <ul className="mt-2.5 space-y-2">
                      {candidateDetail.recommendReasons.map((reason) => (
                        <li
                          key={reason.index}
                          className="flex items-start gap-2 text-xs leading-relaxed"
                        >
                          <button
                            type="button"
                            aria-pressed={activeEvidenceIndex === reason.evidenceIndex}
                            onClick={() => handleEvidenceJump(reason.evidenceIndex)}
                            className="evidence-badge mt-0.5 shrink-0"
                          >
                            E{reason.evidenceIndex}
                          </button>
                          <span
                            className={cn(
                              'wrap-anywhere text-ink-primary',
                              reason.clearedByVerification &&
                                'text-ink-muted line-through'
                            )}
                          >
                            {reason.text}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  {candidateDetail.riskPoints.length > 0 && (
                    <div className="rounded-card border border-warning-border bg-warning-bg/50 p-4">
                      <h3 className="flex items-center gap-1.5 text-xs font-bold text-warning-fg">
                        <AlertTriangle className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                        <span>待进一步核查的风险与存疑点</span>
                      </h3>
                      <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-relaxed text-ink-primary">
                        {candidateDetail.riskPoints.map((risk, idx) => (
                          <li key={idx} className="wrap-anywhere">
                            {risk}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>

                {/* 多模型分歧折叠区 (<details> 默认折叠) */}
                {candidateDetail.modelDisagreements &&
                  candidateDetail.modelDisagreements.length > 0 && (
                    <details className="rounded-card border border-border-subtle bg-canvas p-3.5">
                      <summary className="cursor-pointer text-xs font-bold text-ink-primary">
                        展开三模型打分明细（{candidateDetail.modelDisagreements.length} 个子模型）
                      </summary>
                      <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-3">
                        {candidateDetail.modelDisagreements.map((m) => {
                          const hasSlash = m.model.includes('/')
                          const [provider, modelName] = hasSlash
                            ? [m.model.split('/')[0], m.model.split('/').slice(1).join('/')]
                            : ['', m.model]
                          const providerTag =
                            provider === 'teleai'
                              ? '天翼AI'
                              : provider === 'dashscope'
                                ? '阿里云百炼'
                                : provider || '云端模型'
                          return (
                            <div
                              key={m.model}
                              title={m.model}
                              className="rounded-control border border-border-subtle bg-surface px-2.5 py-2"
                            >
                              <div className="text-[10px] font-medium text-ink-muted">{providerTag}</div>
                              <div className="break-all font-mono text-[11px] font-medium text-ink-secondary">
                                {modelName}
                              </div>
                              <div className="tabular-nums-strict mt-1 text-sm font-bold text-ink-primary">
                                {fmtScore.format(m.score)}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </details>
                  )}

                {/* 人工复核与分数校准表单（仅 HR 管理员可见且物理 key 隔离） */}
                {isAdmin && (
                  <form
                    key={adminIsolationKey}
                    onSubmit={handleSubmitOverride}
                    className="space-y-3 rounded-card border border-border-control bg-canvas p-4"
                  >
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-bold text-ink-primary">
                        HR 人工复核与分数校准
                      </h3>
                      <span className="text-[11px] text-ink-muted">
                        快捷键 1/2/3 可切换推荐等级
                      </span>
                    </div>

                    {conflictAlert && (
                      <div className="rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
                        {conflictAlert}
                      </div>
                    )}

                    {formError && (
                      <div className="rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
                        {formError}
                      </div>
                    )}

                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <label
                          htmlFor="override-score"
                          className="mb-1 block text-xs font-medium text-ink-secondary"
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
                          className="tabular-nums-strict h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs font-semibold text-ink-primary"
                        />
                      </div>

                      <div>
                        <span className="mb-1 block text-xs font-medium text-ink-secondary">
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
                                'h-9 rounded-control border text-xs font-medium transition-colors',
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
                        className="mb-1 block text-xs font-medium text-ink-secondary"
                      >
                        校准理由（必填，至少 5 个字符，记入审计）
                      </label>
                      <textarea
                        id="override-reason"
                        rows={3}
                        value={reasonInput}
                        onChange={(e) => {
                          setReasonInput(e.target.value)
                          setOverrideDirty(true)
                        }}
                        placeholder="请说明调整得分或推荐等级的关键证据依据..."
                        className="w-full rounded-control border border-border-control bg-surface p-2.5 text-xs text-ink-primary placeholder:text-ink-muted"
                      />
                    </div>

                    {(candidateDetail.hasPromptInjection || candidateDetail.knockoutFailed) && (
                      <label className="flex cursor-pointer items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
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

                    <div className="flex items-center justify-end gap-2">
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
                      <Button
                        type="submit"
                        variant="primary"
                        loading={isSubmittingOverride}
                      >
                        提交人工校准并重排
                      </Button>
                    </div>
                  </form>
                )}
              </div>
            </section>
          </div>
        )}
      </aside>

      {/* 未保存校准草稿二次确认弹窗 */}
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
