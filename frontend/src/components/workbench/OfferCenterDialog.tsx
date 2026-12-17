import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BellRing,
  CheckCircle2,
  Download,
  Eye,
  FileCheck2,
  RefreshCw,
  Send,
  XCircle,
} from 'lucide-react'
import {
  approveOfferStep,
  createOfferApproval,
  downloadOfferDocxBlob,
  fetchOffers,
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
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { resolveCandidateName } from '@/utils/formatters'
import type { OfferRecordItem } from '@/types/hirejudge'

interface OfferCenterDialogProps {
  onOfferChanged: () => void
}

const OFFER_STATUS_BADGE: Record<
  OfferRecordItem['status'],
  { label: string; variant: 'warning' | 'success' | 'danger' | 'calibrated' }
> = {
  pending_approval: { label: '审批流转中', variant: 'warning' },
  approved: { label: '终审已签发（待发送）', variant: 'calibrated' },
  rejected: { label: '已驳回', variant: 'danger' },
  sent: { label: '正式 Offer 已发送', variant: 'success' },
}

export function OfferCenterDialog({ onOfferChanged }: OfferCenterDialogProps) {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    offerCenterDialogOpen,
    offerDraftTarget,
    setOfferCenterDialogOpen,
    openOfferDraftForCandidate,
    registerObjectUrl,
    showToast,
  } = useWorkbenchStore()

  // 定薪表单状态
  const [jobLevel, setJobLevel] = React.useState('P7')
  const [baseSalaryMonthly, setBaseSalaryMonthly] = React.useState(30000)
  const [bonusMonths, setBonusMonths] = React.useState(3)
  const [probationMonths, setProbationMonths] = React.useState(3)
  const [probationSalaryRatio, setProbationSalaryRatio] = React.useState(100)
  const [expectedOnboardDate, setExpectedOnboardDate] = React.useState(() => {
    const d = new Date(Date.now() + 14 * 24 * 3600 * 1000)
    return d.toISOString().slice(0, 10)
  })
  const [workLocation, setWorkLocation] = React.useState('上海 · 张江研发中心')
  const [department, setDepartment] = React.useState('核心业务研发部')
  const [remarks, setRemarks] = React.useState('含每月餐补 800 元及年度体检福利')
  const [managerName, setManagerName] = React.useState('王架构总监')
  const [managerEmail, setManagerEmail] = React.useState('manager_approver@qq.com')
  const [hrbpName, setHrbpName] = React.useState('李薪酬BP')
  const [hrbpEmail, setHrbpEmail] = React.useState('hrbp_approver@qq.com')

  const [isCreating, setIsCreating] = React.useState(false)
  const [busyOfferId, setBusyOfferId] = React.useState<string | null>(null)
  const [previewOffer, setPreviewOffer] = React.useState<OfferRecordItem | null>(null)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)

  const offersQuery = useQuery({
    queryKey: ['offers', viewEpoch],
    enabled: offerCenterDialogOpen && role === 'hr_admin',
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchOffers(null, { signal, roleMode: role, viewEpoch }),
  })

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
    setIsCreating(true)
    try {
      const created = await createOfferApproval(
        offerDraftTarget.jobId,
        offerDraftTarget.candidateId,
        {
          jobTitle: offerDraftTarget.jobTitle,
          department,
          jobLevel,
          baseSalaryMonthly,
          bonusMonths,
          probationMonths,
          probationSalaryRatio,
          expectedOnboardDate,
          workLocation,
          remarks,
          managerApproverName: managerName,
          managerApproverEmail: managerEmail,
          hrbpApproverName: hrbpName,
          hrbpApproverEmail: hrbpEmail,
        },
        { roleMode: role, viewEpoch }
      )
      showToast(`已自动套用 Word 模板生成 ${created.offerNumber} 并发起二级审批`)
      openOfferDraftForCandidate(null)
      setPreviewOffer(created)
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
      if (previewOffer?.id === updated.id) setPreviewOffer(updated)
      await refreshAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '审批操作失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const handleReject = async (offer: OfferRecordItem) => {
    setBusyOfferId(offer.id)
    try {
      const updated = await rejectOfferStep(offer.id, '薪酬带宽需进一步核定，请调整后重新发起', {
        roleMode: role,
        viewEpoch,
      })
      showToast(`已驳回 ${updated.offerNumber}，候选人状态已回退至待定薪`)
      if (previewOffer?.id === updated.id) setPreviewOffer(updated)
      await refreshAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '驳回操作失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const handleRemind = async (offer: OfferRecordItem) => {
    setBusyOfferId(offer.id)
    try {
      const updated = await remindOfferApprover(offer.id, { roleMode: role, viewEpoch })
      showToast(`已向当前待办审批人发送催办提醒（累计第 ${updated.remindCount} 次催办）`)
      if (previewOffer?.id === updated.id) setPreviewOffer(updated)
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

  const handleSendOfferEmail = async (offer: OfferRecordItem) => {
    setBusyOfferId(offer.id)
    try {
      const res = await sendApprovedOfferEmail(offer.id, { roleMode: role, viewEpoch })
      showToast(`${res.offerNumber}：${res.message}`)
      await refreshAll()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '发送正式 Offer 邮件失败')
    } finally {
      setBusyOfferId(null)
    }
  }

  const offers = offersQuery.data ?? []

  return (
    <Dialog open={offerCenterDialogOpen} onOpenChange={setOfferCenterDialogOpen}>
      <DialogContent className="flex h-[88vh] max-w-5xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <div className="flex items-center justify-between gap-2 pr-6">
            <div>
              <DialogTitle className="flex items-center gap-2">
                <FileCheck2 className="h-4 w-4 text-accent" aria-hidden="true" />
                <span>录用定薪审批、催办与电子 Offer 签发中心</span>
              </DialogTitle>
              <DialogDescription>
                自动套用 Word (.docx) 模板杜绝手工改薪错误，支持二级审批、超时一键催审批及审批通过后人工手动发送正式电子 Offer。
              </DialogDescription>
            </div>
            <Button
              variant="default"
              size="sm"
              loading={offersQuery.isFetching}
              onClick={() => void offersQuery.refetch()}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>刷新</span>
            </Button>
          </div>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
          {/* 1. 新建定薪并发起审批表单（从候选人抽屉点击发起定薪时展开） */}
          {offerDraftTarget && (
            <form
              onSubmit={handleCreateOffer}
              className="space-y-3 rounded-card border border-accent bg-accent-soft/40 p-4 text-xs"
            >
              <div className="flex items-center justify-between">
                <div className="font-bold text-ink-primary">
                  为 {resolveCandidateName(offerDraftTarget.realName, offerDraftTarget.candidateCode)}（{offerDraftTarget.jobTitle}）录用定薪并自动套模板发起审批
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
                  <label htmlFor="offer-level" className="mb-1 block font-medium text-ink-secondary">
                    职级
                  </label>
                  <input
                    id="offer-level"
                    type="text"
                    value={jobLevel}
                    onChange={(e) => setJobLevel(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-salary" className="mb-1 block font-medium text-ink-secondary">
                    基本月薪（元/月）
                  </label>
                  <input
                    id="offer-salary"
                    type="number"
                    min={1000}
                    step={500}
                    value={baseSalaryMonthly}
                    onChange={(e) => setBaseSalaryMonthly(Number(e.target.value) || 0)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 font-mono text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-bonus" className="mb-1 block font-medium text-ink-secondary">
                    目标年终月数
                  </label>
                  <input
                    id="offer-bonus"
                    type="number"
                    min={0}
                    max={24}
                    step={0.5}
                    value={bonusMonths}
                    onChange={(e) => setBonusMonths(Number(e.target.value) || 0)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 font-mono text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-onboard" className="mb-1 block font-medium text-ink-secondary">
                    期望入职日期
                  </label>
                  <input
                    id="offer-onboard"
                    type="date"
                    value={expectedOnboardDate}
                    onChange={(e) => setExpectedOnboardDate(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label htmlFor="offer-dept" className="mb-1 block font-medium text-ink-secondary">
                    录用部门
                  </label>
                  <input
                    id="offer-dept"
                    type="text"
                    value={department}
                    onChange={(e) => setDepartment(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-loc" className="mb-1 block font-medium text-ink-secondary">
                    工作地点
                  </label>
                  <input
                    id="offer-loc"
                    type="text"
                    value={workLocation}
                    onChange={(e) => setWorkLocation(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-prob-m" className="mb-1 block font-medium text-ink-secondary">
                    试用期（月）
                  </label>
                  <input
                    id="offer-prob-m"
                    type="number"
                    min={0}
                    max={6}
                    value={probationMonths}
                    onChange={(e) => setProbationMonths(Number(e.target.value) || 0)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-prob-r" className="mb-1 block font-medium text-ink-secondary">
                    试用期薪资比例（%）
                  </label>
                  <input
                    id="offer-prob-r"
                    type="number"
                    min={80}
                    max={100}
                    value={probationSalaryRatio}
                    onChange={(e) => setProbationSalaryRatio(Number(e.target.value) || 100)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label htmlFor="offer-m-name" className="mb-1 block font-medium text-ink-secondary">
                    1级审批人（用人主管）
                  </label>
                  <input
                    id="offer-m-name"
                    type="text"
                    value={managerName}
                    onChange={(e) => setManagerName(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-m-mail" className="mb-1 block font-medium text-ink-secondary">
                    1级审批人催办邮箱
                  </label>
                  <input
                    id="offer-m-mail"
                    type="email"
                    value={managerEmail}
                    onChange={(e) => setManagerEmail(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-h-name" className="mb-1 block font-medium text-ink-secondary">
                    2级审批人（薪酬HRBP）
                  </label>
                  <input
                    id="offer-h-name"
                    type="text"
                    value={hrbpName}
                    onChange={(e) => setHrbpName(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
                <div>
                  <label htmlFor="offer-h-mail" className="mb-1 block font-medium text-ink-secondary">
                    2级审批人催办邮箱
                  </label>
                  <input
                    id="offer-h-mail"
                    type="email"
                    value={hrbpEmail}
                    onChange={(e) => setHrbpEmail(e.target.value)}
                    className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="offer-remarks" className="mb-1 block font-medium text-ink-secondary">
                  补充薪酬与特别约定（自动写入电子 Offer Word 模板）
                </label>
                <input
                  id="offer-remarks"
                  type="text"
                  value={remarks}
                  onChange={(e) => setRemarks(e.target.value)}
                  className="h-9 w-full rounded-control border border-border-control bg-surface px-2.5 text-ink-primary"
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="text-ink-primary">
                  自动测算税前年总包：
                  <strong className="ml-1 font-mono text-sm text-accent">
                    ¥{estimatedAnnual.toLocaleString()} / 年
                  </strong>
                  <span className="ml-2 text-ink-muted">（提交后自动生成 .docx 电子 Offer 并进入审批流）</span>
                </div>
                <Button type="submit" variant="primary" loading={isCreating}>
                  套模板生成 Offer 并发起二级审批
                </Button>
              </div>
            </form>
          )}

          {/* 2. 审批列表与操作面板 */}
          {offers.length === 0 ? (
            <div className="rounded-card border border-dashed border-border-control bg-canvas p-8 text-center text-xs text-ink-muted">
              暂无录用定薪审批记录。请在候选人双栏抽屉中录入「面试通过」后，点击「定薪并发起 Offer 审批」。
            </div>
          ) : (
            <div className="space-y-3">
              {offers.map((offer) => {
                const st = OFFER_STATUS_BADGE[offer.status]
                const busy = busyOfferId === offer.id
                return (
                  <div
                    key={offer.id}
                    className="space-y-3 rounded-card border border-border-subtle bg-surface p-4 shadow-card"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-sm font-bold text-ink-primary">
                            {offer.offerNumber}
                          </span>
                          <Badge variant={st.variant}>{st.label}</Badge>
                          <Badge variant="neutral">
                            {resolveCandidateName(offer.realName, offer.candidateCode)} · {offer.jobLevel}
                          </Badge>
                          {offer.remindCount > 0 && (
                            <Badge variant="warning">已催办 {offer.remindCount} 次</Badge>
                          )}
                        </div>
                        <div className="text-xs text-ink-secondary">
                          {offer.jobTitle}（{offer.department}）· 月薪 ¥{offer.baseSalaryMonthly.toLocaleString()} ×{' '}
                          {(12 + offer.bonusMonths).toFixed(1)} 薪 · 预估年包{' '}
                          <strong className="text-ink-primary">
                            ¥{offer.annualPackageEstimate.toLocaleString()}
                          </strong>{' '}
                          · 预计入职 {offer.expectedOnboardDate}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        {offer.status === 'pending_approval' && (
                          <>
                            <Button
                              variant="primary"
                              size="sm"
                              loading={busy}
                              onClick={() => void handleApprove(offer)}
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>同意当前审批</span>
                            </Button>
                            <Button
                              variant="default"
                              size="sm"
                              loading={busy}
                              onClick={() => void handleRemind(offer)}
                            >
                              <BellRing className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>一键催审批</span>
                            </Button>
                            <Button
                              variant="danger"
                              size="sm"
                              loading={busy}
                              onClick={() => void handleReject(offer)}
                            >
                              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>驳回</span>
                            </Button>
                          </>
                        )}

                        <Button
                          variant="default"
                          size="sm"
                          onClick={() =>
                            setPreviewOffer(previewOffer?.id === offer.id ? null : offer)
                          }
                        >
                          <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>{previewOffer?.id === offer.id ? '收起预览' : '预览电子 Offer'}</span>
                        </Button>

                        {offer.hasDocx && (
                          <Button
                            variant="default"
                            size="sm"
                            loading={busy}
                            onClick={() => void handleDownloadDocx(offer)}
                          >
                            <Download className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>下载 .docx</span>
                          </Button>
                        )}

                        {(offer.status === 'approved' || offer.status === 'sent') && (
                          <Button
                            variant="primary"
                            size="sm"
                            loading={busy}
                            onClick={() => void handleSendOfferEmail(offer)}
                          >
                            <Send className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>{offer.status === 'sent' ? '重新发送 Offer 邮件' : '手动发送 Offer 邮件'}</span>
                          </Button>
                        )}
                      </div>
                    </div>

                    {/* 二级审批链进度条 */}
                    <div className="grid gap-2 sm:grid-cols-2">
                      {offer.approvalSteps.map((step) => (
                        <div
                          key={step.id}
                          className="flex items-center justify-between rounded-control border border-border-subtle bg-canvas px-3 py-2 text-xs"
                        >
                          <div>
                            <div className="font-semibold text-ink-primary">
                              第 {step.stepOrder} 级 · {step.approverRole}（{step.approverName}）
                            </div>
                            <div className="text-[11px] text-ink-muted">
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

                    {/* 内嵌电子 Offer HTML 预览 */}
                    {previewOffer?.id === offer.id && offer.renderedHtml && (
                      <div className="overflow-hidden rounded-control border border-border-control bg-white">
                        <iframe
                          title={`电子 Offer 预览 ${offer.offerNumber}`}
                          sandbox=""
                          srcDoc={offer.renderedHtml}
                          className="h-80 w-full border-0 bg-white"
                        />
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
