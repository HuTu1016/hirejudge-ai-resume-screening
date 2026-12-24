import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BellRing,
  CheckCircle2,
  Download,
  FileCheck2,
  Mail,
  Paperclip,
  RefreshCw,
  Send,
  XCircle,
} from 'lucide-react'
import {
  approveOfferStep,
  createOfferApproval,
  downloadOfferDocxBlob,
  fetchEmailOutbox,
  fetchJobMembers,
  fetchOffers,
  fetchUsers,
  rejectOfferStep,
  remindOfferApprover,
  sendApprovedOfferEmail,
} from '@/api/hirejudge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { OFFER_REJECT_PRESETS } from '@/constants/labels'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { resolveCandidateName } from '@/utils/formatters'
import type { EmailOutboxItem, JobProfile, OfferRecordItem } from '@/types/hirejudge'
import { cn } from '@/lib/utils'

interface OfferAndOutboxViewProps {
  jobs?: JobProfile[]
  onOfferChanged: () => void
}

const OFFER_STATUS_BADGE: Record<
  OfferRecordItem['status'],
  { label: string; variant: 'warning' | 'success' | 'danger' | 'calibrated' }
> = {
  pending_approval: { label: '审批流转中', variant: 'warning' },
  approved: { label: '终审已签发', variant: 'calibrated' },
  rejected: { label: '已驳回', variant: 'danger' },
  sent: { label: '已发送 Offer', variant: 'success' },
}

const EMAIL_TYPE_LABEL: Record<EmailOutboxItem['emailType'], string> = {
  interview_invite: '腾讯会议约面',
  screening_reject: '初筛婉拒',
  interview_pass: '面试通过',
  interview_reject: '面试婉拒',
  offer_letter: '正式电子 Offer',
  approval_remind: '审批催办提醒',
}

/** 一级全屏 Master-Detail 视图：合并「Offer 定薪审批中心」与「发件记录箱」 */
export function OfferAndOutboxView({ jobs = [], onOfferChanged }: OfferAndOutboxViewProps) {
  const queryClient = useQueryClient()
  const {
    role,
    systemRole,
    viewEpoch,
    offerCenterTab,
    offerDraftTarget,
    setOfferCenterTab,
    openOfferDraftForCandidate,
    registerObjectUrl,
    showToast,
  } = useWorkbenchStore()

  const canViewOffers = systemRole === 'admin' || systemRole === 'hr' || systemRole === 'approver'
  const canApproveOffers = systemRole === 'admin' || systemRole === 'approver'
  const canOperateHrOffers = role === 'hr_admin' && (systemRole === 'admin' || systemRole === 'hr')

  React.useEffect(() => {
    if (!canOperateHrOffers && offerCenterTab !== 'offers') {
      setOfferCenterTab('offers')
    }
  }, [canOperateHrOffers, offerCenterTab, setOfferCenterTab])

  // 定薪表单状态（不写死假部门/假审批人，自动带入当前岗位与已授权审批主管）
  const [jobLevel, setJobLevel] = React.useState('')
  const [baseSalaryMonthly, setBaseSalaryMonthly] = React.useState(20000)
  const [bonusMonths, setBonusMonths] = React.useState(2)
  const [probationMonths, setProbationMonths] = React.useState(3)
  const [probationSalaryRatio, setProbationSalaryRatio] = React.useState(100)
  const [expectedOnboardDate, setExpectedOnboardDate] = React.useState(() => {
    const d = new Date(Date.now() + 14 * 24 * 3600 * 1000)
    return d.toISOString().slice(0, 10)
  })
  const [workLocation, setWorkLocation] = React.useState(() => {
    try {
      return window.localStorage.getItem('hirejudge_last_work_location') || ''
    } catch {
      return ''
    }
  })
  const [department, setDepartment] = React.useState('')
  const [remarks, setRemarks] = React.useState('')
  const [managerName, setManagerName] = React.useState('')
  const [managerEmail, setManagerEmail] = React.useState('')
  const [hrbpName, setHrbpName] = React.useState('')
  const [hrbpEmail, setHrbpEmail] = React.useState('')

  const [isCreating, setIsCreating] = React.useState(false)
  const [busyOfferId, setBusyOfferId] = React.useState<string | null>(null)
  const [selectedOfferId, setSelectedOfferId] = React.useState<string | null>(null)
  const [selectedEmailId, setSelectedEmailId] = React.useState<string | null>(null)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [rejectTarget, setRejectTarget] = React.useState<OfferRecordItem | null>(null)
  const [rejectReason, setRejectReason] = React.useState('')
  const [rejectError, setRejectError] = React.useState<string | null>(null)
  const [sendConfirmTarget, setSendConfirmTarget] = React.useState<OfferRecordItem | null>(null)

  // 自动从当前岗位与岗位协作成员带入所属部门与审批主管
  React.useEffect(() => {
    if (!offerDraftTarget) return
    const targetJob = jobs.find((j) => j.id === offerDraftTarget.jobId)
    setDepartment(targetJob?.department?.trim() || '')
    setErrorMsg(null)
    let cancelled = false
    const ctx = { roleMode: role, viewEpoch }
    void Promise.all([
      fetchJobMembers(offerDraftTarget.jobId, ctx).catch(() => []),
      fetchUsers(ctx).catch(() => []),
    ]).then(([members, users]) => {
      if (cancelled) return
      const memberIds = new Set(members.map((m) => m.userId))
      const boundApprovers = users.filter((u) => u.isActive && u.role === 'approver' && memberIds.has(u.id))
      const fallbackApprovers = users.filter((u) => u.isActive && u.role === 'approver')
      const primaryApprover = boundApprovers[0] ?? fallbackApprovers[0]
      const secondaryHr = users.find((u) => u.isActive && (u.role === 'hr' || u.role === 'admin'))
      if (primaryApprover) {
        setManagerName((prev) => prev || primaryApprover.displayName)
        setManagerEmail((prev) =>
          prev || (primaryApprover.username.includes('@') ? primaryApprover.username : '')
        )
      }
      if (secondaryHr) {
        setHrbpName((prev) => prev || secondaryHr.displayName)
        setHrbpEmail((prev) =>
          prev || (secondaryHr.username.includes('@') ? secondaryHr.username : '')
        )
      }
    })
    return () => {
      cancelled = true
    }
  }, [offerDraftTarget, jobs, role, viewEpoch])

  const offersQuery = useQuery({
    queryKey: ['offers', viewEpoch, systemRole],
    enabled: canViewOffers,
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchOffers(null, { signal, roleMode: role, viewEpoch }),
  })

  const outboxQuery = useQuery({
    queryKey: ['emailOutbox', viewEpoch, systemRole],
    enabled: canOperateHrOffers,
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchEmailOutbox(null, { signal, roleMode: role, viewEpoch }),
  })

  const offers = offersQuery.data ?? []
  const emails = outboxQuery.data ?? []
  const activeOffer = offers.find((o) => o.id === selectedOfferId) ?? offers[0] ?? null
  const activeEmail = emails.find((e) => e.id === selectedEmailId) ?? emails[0] ?? null
  const estimatedAnnual = Math.round(baseSalaryMonthly * (12 + bonusMonths))

  const refreshAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['offers'] }),
      queryClient.invalidateQueries({ queryKey: ['candidateFeed'] }),
      queryClient.invalidateQueries({ queryKey: ['candidateDetail'] }),
      queryClient.invalidateQueries({ queryKey: ['emailOutbox'] }),
    ])
    onOfferChanged()
  }

  const handleCreateOffer = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!offerDraftTarget) return
    setErrorMsg(null)
    if (!department.trim() || !workLocation.trim() || !jobLevel.trim()) {
      setErrorMsg('请先填写职级、录用部门与工作地点')
      return
    }
    if (!managerName.trim() || !managerEmail.trim() || !hrbpName.trim() || !hrbpEmail.trim()) {
      setErrorMsg('请补全一级与二级审批人姓名及邮箱，确保审批通知准确送达')
      return
    }
    try {
      window.localStorage.setItem('hirejudge_last_work_location', workLocation.trim())
    } catch {
      // 忽略
    }
    setIsCreating(true)
    try {
      const created = await createOfferApproval(
        offerDraftTarget.jobId,
        offerDraftTarget.candidateId,
        {
          jobTitle: offerDraftTarget.jobTitle,
          department: department.trim(),
          jobLevel: jobLevel.trim(),
          baseSalaryMonthly,
          bonusMonths,
          probationMonths,
          probationSalaryRatio,
          expectedOnboardDate,
          workLocation: workLocation.trim(),
          remarks: remarks.trim(),
          managerApproverName: managerName.trim(),
          managerApproverEmail: managerEmail.trim(),
          hrbpApproverName: hrbpName.trim(),
          hrbpApproverEmail: hrbpEmail.trim(),
        },
        { roleMode: role, viewEpoch }
      )
      showToast(`已生成电子 Offer ${created.offerNumber} 并提交二级审批`)
      openOfferDraftForCandidate(null)
      setSelectedOfferId(created.id)
      await refreshAll()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '发起定薪审批失败')
    } finally {
      setIsCreating(false)
    }
  }

  const handleApprove = async (offer: OfferRecordItem) => {
    setBusyOfferId(offer.id)
    try {
      const updated = await approveOfferStep(offer.id, '同意按核定薪资方案录用', {
        roleMode: role,
        viewEpoch,
      })
      showToast(
        updated.status === 'approved'
          ? `终审全部通过！正式电子 Offer ${updated.offerNumber} 已签发`
          : `审批节点已同意，流转至下一审批人`
      )
      setSelectedOfferId(updated.id)
      await refreshAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '审批操作失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const openRejectDialog = (offer: OfferRecordItem) => {
    setRejectTarget(offer)
    setRejectReason('')
    setRejectError(null)
  }

  const handleConfirmReject = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!rejectTarget) return
    const cleaned = rejectReason.trim()
    if (cleaned.length < 2) {
      setRejectError('请填写或点选具体的驳回原因，便于 HR 调整后重新发起')
      return
    }
    setBusyOfferId(rejectTarget.id)
    try {
      const updated = await rejectOfferStep(rejectTarget.id, cleaned, {
        roleMode: role,
        viewEpoch,
      })
      showToast(`已驳回 ${updated.offerNumber}，候选人状态已回退至待定薪`)
      setSelectedOfferId(updated.id)
      setRejectTarget(null)
      setRejectReason('')
      await refreshAll()
    } catch (err) {
      setRejectError(err instanceof Error ? err.message : '驳回操作失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const handleRemind = async (offer: OfferRecordItem) => {
    setBusyOfferId(offer.id)
    try {
      const updated = await remindOfferApprover(offer.id, { roleMode: role, viewEpoch })
      showToast(`已向当前待办审批人发送催办提醒（累计第 ${updated.remindCount} 次催办）`)
      setSelectedOfferId(updated.id)
      await refreshAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '催办失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const handleDownloadDocx = async (offer: OfferRecordItem) => {
    setBusyOfferId(offer.id)
    try {
      const blob = await downloadOfferDocxBlob(offer.id, { roleMode: role, viewEpoch })
      const url = URL.createObjectURL(blob)
      registerObjectUrl(url)
      const a = document.createElement('a')
      a.href = url
      a.download = `${offer.offerNumber}.docx`
      document.body.appendChild(a)
      a.click()
      a.remove()
      showToast(`已下载电子 Offer 原件 ${offer.offerNumber}.docx`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : '下载电子 Offer 失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const handleConfirmSendOfferEmail = async () => {
    if (!sendConfirmTarget) return
    const target = sendConfirmTarget
    setBusyOfferId(target.id)
    try {
      const res = await sendApprovedOfferEmail(target.id, { roleMode: role, viewEpoch })
      showToast(`${res.offerNumber}：${res.message}`)
      setSendConfirmTarget(null)
      await refreshAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '发送正式 Offer 邮件失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden px-5 py-6 sm:px-8">
      <div className="mx-auto flex min-h-0 w-full max-w-[1320px] flex-1 flex-col gap-5">
        {/* 顶栏标题与 Apple 分段切换 */}
        <div className="flex shrink-0 flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-soft text-accent">
                {offerCenterTab === 'offers' ? (
                  <FileCheck2 className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                ) : (
                  <Mail className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                )}
              </span>
              <h1 className="text-xl font-semibold tracking-tight text-ink-primary sm:text-2xl">
                {canOperateHrOffers ? '录用定薪审批与邮件发件中心' : '录用定薪审批中心'}
              </h1>
            </div>
            <p className="text-xs text-ink-muted">
              {canOperateHrOffers
                ? '自动套用 Word (.docx) 模板发起二级审批与一键催办；所有面向候选人的邮件均由 HR 人工确认发送并脱敏留痕。'
                : '查看已分配岗位的录用定薪审批单，支持在线审阅电子 Offer 原件并执行审批通过或驳回。'}
            </p>
          </div>

          <div className="flex items-center gap-2.5">
            <div role="tablist" aria-label="Offer 与发件箱切换" className="apple-segmented inline-flex gap-0.5">
              <button
                type="button"
                role="tab"
                aria-selected={offerCenterTab === 'offers'}
                onClick={() => setOfferCenterTab('offers')}
                className={cn(
                  'apple-segmented-item inline-flex min-h-[30px] items-center gap-1.5 px-4 py-1 text-xs font-medium',
                  offerCenterTab === 'offers' ? 'text-ink-primary font-semibold' : 'text-ink-secondary'
                )}
              >
                <FileCheck2 className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                <span>Offer 审批（{offers.length}）</span>
              </button>
              {canOperateHrOffers && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={offerCenterTab === 'outbox'}
                  onClick={() => setOfferCenterTab('outbox')}
                  className={cn(
                    'apple-segmented-item inline-flex min-h-[30px] items-center gap-1.5 px-4 py-1 text-xs font-medium',
                    offerCenterTab === 'outbox' ? 'text-ink-primary font-semibold' : 'text-ink-secondary'
                  )}
                >
                  <Mail className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                  <span>发件记录箱（{emails.length}）</span>
                </button>
              )}
            </div>

            <Button
              variant="default"
              size="default"
              className="rounded-full"
              loading={offersQuery.isFetching || outboxQuery.isFetching}
              onClick={() => {
                void offersQuery.refetch()
                void outboxQuery.refetch()
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>刷新</span>
            </Button>
          </div>
        </div>

        {/* ==================== 视图 A：Offer 审批流与电子预览 ==================== */}
        {offerCenterTab === 'offers' ? (
          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-hidden">
            {/* 新建定薪表单（从抽屉带入目标候选人时展开） */}
            {offerDraftTarget && (
              <form
                onSubmit={handleCreateOffer}
                className="shrink-0 space-y-3.5 rounded-card border border-calibrated-border bg-surface p-5 text-xs shadow-glass"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="text-sm font-semibold text-ink-primary">
                    为 {resolveCandidateName(offerDraftTarget.realName, offerDraftTarget.candidateCode)}（{offerDraftTarget.jobTitle}）录用定薪并发起二级审批
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => openOfferDraftForCandidate(null)}
                  >
                    取消定薪
                  </Button>
                </div>

                {errorMsg && (
                  <div className="rounded-control border border-danger-border bg-danger-bg px-3 py-2 text-danger-fg">
                    {errorMsg}
                  </div>
                )}

                <div className="grid gap-3 sm:grid-cols-4">
                  <div>
                    <label htmlFor="offer-level" className="mb-1 block font-medium text-ink-secondary">职级</label>
                    <input id="offer-level" type="text" value={jobLevel} onChange={(e) => setJobLevel(e.target.value)} placeholder="如 P6 / 高级经理" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-salary" className="mb-1 block font-medium text-ink-secondary">基本月薪（元）</label>
                    <input id="offer-salary" type="number" min={1000} step={500} value={baseSalaryMonthly} onChange={(e) => setBaseSalaryMonthly(Number(e.target.value) || 0)} className="apple-input min-h-[34px] w-full px-3 font-mono text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-bonus" className="mb-1 block font-medium text-ink-secondary">目标年终月数</label>
                    <input id="offer-bonus" type="number" min={0} max={24} step={0.5} value={bonusMonths} onChange={(e) => setBonusMonths(Number(e.target.value) || 0)} className="apple-input min-h-[34px] w-full px-3 font-mono text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-onboard" className="mb-1 block font-medium text-ink-secondary">期望入职日期</label>
                    <input id="offer-onboard" type="date" value={expectedOnboardDate} onChange={(e) => setExpectedOnboardDate(e.target.value)} className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-dept" className="mb-1 block font-medium text-ink-secondary">录用部门</label>
                    <input id="offer-dept" type="text" value={department} onChange={(e) => setDepartment(e.target.value)} placeholder="自动带入岗位所属部门" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-loc" className="mb-1 block font-medium text-ink-secondary">工作地点</label>
                    <input id="offer-loc" type="text" value={workLocation} onChange={(e) => setWorkLocation(e.target.value)} placeholder="如 上海 · 浦东办公区" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-prob-m" className="mb-1 block font-medium text-ink-secondary">试用期（月）</label>
                    <input id="offer-prob-m" type="number" min={0} max={6} value={probationMonths} onChange={(e) => setProbationMonths(Number(e.target.value) || 0)} className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-prob-r" className="mb-1 block font-medium text-ink-secondary">试用期薪资比例（%）</label>
                    <input id="offer-prob-r" type="number" min={80} max={100} value={probationSalaryRatio} onChange={(e) => setProbationSalaryRatio(Number(e.target.value) || 100)} className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-m-name" className="mb-1 block font-medium text-ink-secondary">1级审批人（用人主管）</label>
                    <input id="offer-m-name" type="text" value={managerName} onChange={(e) => setManagerName(e.target.value)} placeholder="请输入审批主管姓名" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-m-mail" className="mb-1 block font-medium text-ink-secondary">1级审批邮箱</label>
                    <input id="offer-m-mail" type="email" value={managerEmail} onChange={(e) => setManagerEmail(e.target.value)} placeholder="审批主管邮箱" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-h-name" className="mb-1 block font-medium text-ink-secondary">2级审批人（HRBP）</label>
                    <input id="offer-h-name" type="text" value={hrbpName} onChange={(e) => setHrbpName(e.target.value)} placeholder="请输入薪酬/HRBP姓名" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                  <div>
                    <label htmlFor="offer-h-mail" className="mb-1 block font-medium text-ink-secondary">2级审批邮箱</label>
                    <input id="offer-h-mail" type="email" value={hrbpEmail} onChange={(e) => setHrbpEmail(e.target.value)} placeholder="HRBP 审批邮箱" className="apple-input min-h-[34px] w-full px-3 text-xs" />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <div className="flex flex-1 items-center gap-3">
                    <input
                      id="offer-remarks"
                      type="text"
                      value={remarks}
                      onChange={(e) => setRemarks(e.target.value)}
                      placeholder="补充薪酬约定（自动写入电子 Offer Word 模板）"
                      className="apple-input min-h-[34px] max-w-md flex-1 px-3 text-xs"
                    />
                    <span className="shrink-0 text-ink-secondary">
                      预估税前年总包：
                      <strong className="ml-1 font-mono text-sm text-accent">
                        ¥{estimatedAnnual.toLocaleString()}
                      </strong>
                    </span>
                  </div>
                  <Button type="submit" variant="primary" className="rounded-full" loading={isCreating}>
                    套模板生成 Offer 并发起审批
                  </Button>
                </div>
              </form>
            )}

            {/* Master-Detail 主从双栏 */}
            {offers.length === 0 ? (
              <div className="rounded-card border border-dashed border-border-control bg-surface/85 px-6 py-16 text-center text-xs text-ink-muted shadow-card">
                暂无录用定薪审批记录。请在筛选看板打开候选人双栏核验抽屉 →「面试与定薪」分段中发起 Offer 审批。
              </div>
            ) : (
              <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 overflow-hidden lg:grid-cols-[360px_1fr]">
                {/* 左列 Offer 列表 */}
                <div className="overflow-y-auto rounded-card border border-border-subtle bg-surface shadow-card">
                  <div className="divide-y divide-border-subtle">
                    {offers.map((offer) => {
                      const st = OFFER_STATUS_BADGE[offer.status]
                      const selected = activeOffer?.id === offer.id
                      return (
                        <button
                          key={offer.id}
                          type="button"
                          onClick={() => setSelectedOfferId(offer.id)}
                          className={cn(
                            'w-full px-4 py-3.5 text-left transition-colors',
                            selected ? 'bg-accent-soft/80' : 'hover:bg-surface-hover'
                          )}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-xs font-semibold text-ink-primary">
                              {offer.offerNumber}
                            </span>
                            <Badge variant={st.variant}>{st.label}</Badge>
                          </div>
                          <div className="mt-1.5 text-xs font-medium text-ink-primary">
                            {resolveCandidateName(offer.realName, offer.candidateCode)} · {offer.jobTitle}
                          </div>
                          <div className="mt-1 flex items-center justify-between text-[11px] text-ink-muted">
                            <span className="tabular-nums-strict">
                              {offer.jobLevel} · ¥{offer.annualPackageEstimate.toLocaleString()}/年
                            </span>
                            {offer.remindCount > 0 && (
                              <span className="text-warning-fg">已催 {offer.remindCount} 次</span>
                            )}
                          </div>
                        </button>
                      )
                    })}
                  </div>
                </div>

                {/* 右列：审批链操作 + 电子 Offer 高保真预览 */}
                {activeOffer && (
                  <div className="flex min-h-0 flex-col overflow-hidden rounded-card border border-border-subtle bg-surface shadow-card">
                    <div className="shrink-0 space-y-3 border-b border-border-subtle bg-canvas/60 p-5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-sm font-semibold text-ink-primary">
                              {activeOffer.offerNumber}
                            </span>
                            <Badge variant={OFFER_STATUS_BADGE[activeOffer.status].variant}>
                              {OFFER_STATUS_BADGE[activeOffer.status].label}
                            </Badge>
                            <Badge variant="neutral">
                              {resolveCandidateName(activeOffer.realName, activeOffer.candidateCode)} · {activeOffer.jobLevel}
                            </Badge>
                          </div>
                          <p className="text-xs text-ink-secondary">
                            {activeOffer.jobTitle}（{activeOffer.department}）· 月薪 ¥
                            {activeOffer.baseSalaryMonthly.toLocaleString()} ×{' '}
                            {(12 + activeOffer.bonusMonths).toFixed(1)} 薪 · 预计入职{' '}
                            {activeOffer.expectedOnboardDate}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {activeOffer.status === 'pending_approval' && (
                            <>
                              {canApproveOffers && (
                                <Button
                                  variant="primary"
                                  size="sm"
                                  className="rounded-full"
                                  loading={busyOfferId === activeOffer.id}
                                  onClick={() => void handleApprove(activeOffer)}
                                >
                                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                                  <span>同意当前节点</span>
                                </Button>
                              )}
                              {canOperateHrOffers && (
                                <Button
                                  variant="default"
                                  size="sm"
                                  className="rounded-full"
                                  loading={busyOfferId === activeOffer.id}
                                  onClick={() => void handleRemind(activeOffer)}
                                >
                                  <BellRing className="h-3.5 w-3.5" aria-hidden="true" />
                                  <span>一键催审批</span>
                                </Button>
                              )}
                              {canApproveOffers && (
                                <Button
                                  variant="danger"
                                  size="sm"
                                  className="rounded-full"
                                  loading={busyOfferId === activeOffer.id}
                                  onClick={() => openRejectDialog(activeOffer)}
                                >
                                  <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                                  <span>驳回</span>
                                </Button>
                              )}
                            </>
                          )}
                          {activeOffer.hasDocx && (
                            <Button
                              variant="default"
                              size="sm"
                              className="rounded-full"
                              loading={busyOfferId === activeOffer.id}
                              onClick={() => void handleDownloadDocx(activeOffer)}
                            >
                              <Download className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>下载 .docx</span>
                            </Button>
                          )}
                          {canOperateHrOffers && (activeOffer.status === 'approved' || activeOffer.status === 'sent') && (
                            <Button
                              variant="primary"
                              size="sm"
                              className="rounded-full"
                              loading={busyOfferId === activeOffer.id}
                              onClick={() => setSendConfirmTarget(activeOffer)}
                            >
                              <Send className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>
                                {activeOffer.status === 'sent' ? '重新发送 Offer 邮件' : '发送正式 Offer 邮件'}
                              </span>
                            </Button>
                          )}
                        </div>
                      </div>

                      {/* 二级审批链节点条 */}
                      <div className="grid gap-2.5 sm:grid-cols-2">
                        {activeOffer.approvalSteps.map((step) => (
                          <div
                            key={step.id}
                            className="flex items-center justify-between rounded-control border border-border-subtle bg-surface px-3.5 py-2.5 text-xs"
                          >
                            <div className="min-w-0">
                              <div className="font-semibold text-ink-primary">
                                第 {step.stepOrder} 级 · {step.approverRole}（{step.approverName}）
                              </div>
                              <div className="truncate text-[11px] text-ink-muted">
                                {step.approverEmailMasked}
                                {step.comment ? ` · ${step.comment}` : ''}
                              </div>
                            </div>
                            <Badge
                              variant={
                                step.status === 'approved'
                                  ? 'success'
                                  : step.status === 'pending'
                                    ? 'warning'
                                    : step.status === 'rejected'
                                      ? 'danger'
                                      : 'neutral'
                              }
                            >
                              {step.status === 'approved'
                                ? '已同意'
                                : step.status === 'pending'
                                  ? '待审批'
                                  : step.status === 'rejected'
                                    ? '已驳回'
                                    : '排队中'}
                            </Badge>
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* 电子 Offer 纸面 HTML 沙盒预览 */}
                    <div className="min-h-0 flex-1 bg-white">
                      {activeOffer.renderedHtml ? (
                        <iframe
                          title={`电子 Offer 预览 ${activeOffer.offerNumber}`}
                          sandbox=""
                          srcDoc={activeOffer.renderedHtml}
                          className="h-full w-full border-0 bg-white"
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center bg-surface text-xs text-ink-muted">
                          该 Offer 暂无 HTML 预览正文
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        ) : (
          /* ==================== 视图 B：QQ 邮箱发件记录箱（Master-Detail） ==================== */
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 overflow-hidden lg:grid-cols-[360px_1fr]">
            <div className="overflow-y-auto rounded-card border border-border-subtle bg-surface shadow-card">
              {emails.length === 0 ? (
                <div className="p-10 text-center text-xs text-ink-muted">
                  {outboxQuery.isLoading
                    ? '正在加载发件记录…'
                    : '暂无发件记录，请先在筛选看板勾选候选人手动触发发信。'}
                </div>
              ) : (
                <div className="divide-y divide-border-subtle">
                  {emails.map((item) => {
                    const selected = activeEmail?.id === item.id
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setSelectedEmailId(item.id)}
                        className={cn(
                          'w-full px-4 py-3.5 text-left transition-colors',
                          selected ? 'bg-accent-soft/80' : 'hover:bg-surface-hover'
                        )}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <Badge variant="neutral">{EMAIL_TYPE_LABEL[item.emailType]}</Badge>
                          <Badge
                            variant={
                              item.status === 'sent'
                                ? 'success'
                                : item.status === 'simulated_sent'
                                  ? 'calibrated'
                                  : 'danger'
                            }
                          >
                            {item.status === 'sent'
                              ? 'QQ 实发'
                              : item.status === 'simulated_sent'
                                ? '沙盒预演'
                                : '失败'}
                          </Badge>
                        </div>
                        <div className="mt-1.5 line-clamp-1 text-xs font-semibold text-ink-primary">
                          {item.subject}
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[11px] text-ink-muted">
                          <span className="font-mono">
                            {item.realName || item.candidateCode ? `${resolveCandidateName(item.realName, item.candidateCode)} · ` : ''}
                            {item.recipientMasked}
                          </span>
                          <span>{item.createdAt.slice(0, 16)}</span>
                        </div>
                        {item.attachmentName && (
                          <div className="mt-1 flex items-center gap-1 text-[11px] text-accent">
                            <Paperclip className="h-3 w-3" aria-hidden="true" />
                            <span className="truncate">{item.attachmentName}</span>
                          </div>
                        )}
                      </button>
                    )
                  })}
                </div>
              )}
            </div>

            <div className="flex min-h-0 flex-col overflow-hidden rounded-card border border-border-subtle bg-surface shadow-card">
              {activeEmail ? (
                <>
                  <div className="shrink-0 space-y-1 border-b border-border-subtle bg-canvas/60 px-5 py-3.5 text-xs">
                    <div className="font-semibold text-ink-primary">{activeEmail.subject}</div>
                    <div className="flex flex-wrap items-center gap-4 text-[11px] text-ink-secondary">
                      <span>
                        脱敏收件人：<code className="font-mono">{activeEmail.recipientMasked}</code>
                      </span>
                      <span>操作管理员：{activeEmail.operatorUsername}</span>
                      {activeEmail.attachmentName && <span>附件：{activeEmail.attachmentName}</span>}
                    </div>
                  </div>
                  <iframe
                    title="邮件正文预览"
                    sandbox=""
                    srcDoc={activeEmail.bodyHtml}
                    className="h-full w-full flex-1 border-0 bg-white"
                  />
                </>
              ) : (
                <div className="flex flex-1 items-center justify-center text-xs text-ink-muted">
                  选择左侧任意发件记录即可在线预览渲染效果
                </div>
              )}
            </div>
          </div>
        )}
      {/* 驳回 Offer 必填原因确认弹窗 */}
      <Dialog
        open={Boolean(rejectTarget)}
        onOpenChange={(open) => {
          if (!open && !busyOfferId) {
            setRejectTarget(null)
            setRejectError(null)
          }
        }}
      >
        <DialogContent className="max-w-[460px]">
          <DialogHeader>
            <DialogTitle>驳回录用定薪审批</DialogTitle>
            <DialogDescription>
              驳回后候选人将退回至「面试通过」阶段，供 HR 调整方案后重新发起审批。
            </DialogDescription>
          </DialogHeader>
          {rejectTarget && (
            <form onSubmit={handleConfirmReject} className="space-y-3 text-xs">
              <div className="rounded-xl border border-[#eceef1] bg-[#fafafa] px-3.5 py-2.5 text-[#3f3f46]">
                <strong className="text-[#18181b]">{rejectTarget.offerNumber}</strong> ·{' '}
                {resolveCandidateName(rejectTarget.realName, rejectTarget.candidateCode)}（{rejectTarget.jobTitle}）
              </div>
              <div className="flex flex-wrap gap-1.5">
                {OFFER_REJECT_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => {
                      setRejectReason(preset)
                      setRejectError(null)
                    }}
                    className={cn(
                      'rounded-full border px-2.5 py-1 text-[11.5px] transition-colors',
                      rejectReason === preset
                        ? 'border-[#18181b] bg-[#18181b] text-white'
                        : 'border-[#e4e5e9] bg-white text-[#52525b] hover:bg-[#f4f4f5]'
                    )}
                  >
                    {preset}
                  </button>
                ))}
              </div>
              <div>
                <label htmlFor="offer-reject-reason" className="mb-1 block font-medium text-[#3f3f46]">
                  驳回原因（必填）
                </label>
                <textarea
                  id="offer-reject-reason"
                  rows={3}
                  required
                  value={rejectReason}
                  onChange={(e) => {
                    setRejectReason(e.target.value)
                    setRejectError(null)
                  }}
                  placeholder="请说明驳回依据与建议调整方向…"
                  className="apple-input w-full rounded-xl p-2.5 text-xs"
                />
              </div>
              {rejectError && (
                <p role="alert" className="text-[#b91c1c]">
                  {rejectError}
                </p>
              )}
              <DialogFooter className="gap-2 pt-1">
                <Button type="button" variant="ghost" disabled={Boolean(busyOfferId)} onClick={() => setRejectTarget(null)}>
                  取消
                </Button>
                <Button type="submit" variant="danger" loading={busyOfferId === rejectTarget.id}>
                  确认驳回
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>

      {/* 正式发送电子 Offer 二次核对弹窗 */}
      <Dialog
        open={Boolean(sendConfirmTarget)}
        onOpenChange={(open) => {
          if (!open && !busyOfferId) setSendConfirmTarget(null)
        }}
      >
        <DialogContent className="max-w-[460px]">
          <DialogHeader>
            <DialogTitle>确认发送正式录用通知书</DialogTitle>
            <DialogDescription>
              邮件一经发出无法撤回，请核对候选人姓名、薪酬总包与附件文件。
            </DialogDescription>
          </DialogHeader>
          {sendConfirmTarget && (
            <div className="space-y-3 text-xs">
              <dl className="grid grid-cols-2 gap-2 rounded-xl border border-[#eceef1] bg-[#fafafa] p-3">
                <div>
                  <dt className="text-[#71717a]">候选人</dt>
                  <dd className="mt-0.5 font-semibold text-[#18181b]">
                    {resolveCandidateName(sendConfirmTarget.realName, sendConfirmTarget.candidateCode)}
                  </dd>
                </div>
                <div>
                  <dt className="text-[#71717a]">录用岗位与职级</dt>
                  <dd className="mt-0.5 font-medium text-[#18181b]">
                    {sendConfirmTarget.jobTitle}（{sendConfirmTarget.jobLevel}）
                  </dd>
                </div>
                <div>
                  <dt className="text-[#71717a]">预估税前年总包</dt>
                  <dd className="mt-0.5 font-mono font-semibold text-[#18181b]">
                    ¥{sendConfirmTarget.annualPackageEstimate.toLocaleString()}
                  </dd>
                </div>
                <div>
                  <dt className="text-[#71717a]">附带录用函文件</dt>
                  <dd className="mt-0.5 font-mono text-[#18181b]">{sendConfirmTarget.offerNumber}.docx</dd>
                </div>
              </dl>
              <DialogFooter className="gap-2 pt-1">
                <Button type="button" variant="ghost" disabled={Boolean(busyOfferId)} onClick={() => setSendConfirmTarget(null)}>
                  取消
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  loading={busyOfferId === sendConfirmTarget.id}
                  onClick={() => void handleConfirmSendOfferEmail()}
                >
                  确认发送 Offer 邮件
                </Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>
      </div>
    </div>
  )
}
