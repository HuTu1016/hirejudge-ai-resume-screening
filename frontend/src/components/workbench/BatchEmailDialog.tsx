import * as React from 'react'
import { Calendar, CheckCircle2, ExternalLink, Mail, RefreshCw, Send, Video } from 'lucide-react'
import {
  sendBatchInterviewInvite,
  sendBatchInterviewPass,
  sendBatchRejectionEmail,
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
import { useWorkbenchStore } from '@/stores/workbench-store'
import { resolveCandidateName } from '@/utils/formatters'
import type { BatchEmailSendResponse, CandidateSummary } from '@/types/hirejudge'

export type BatchEmailMode = 'invite' | 'reject' | 'pass'

interface BatchEmailDialogProps {
  open: boolean
  mode: BatchEmailMode
  jobId: string | null
  jobTitle: string
  selectedCandidates: CandidateSummary[]
  defaultRejectStage?: 'screening' | 'interview'
  defaultNote?: string
  onOpenChange: (open: boolean) => void
  onCompleted: () => void
}

/** 端侧即时解析腾讯会议个人版整段邀请文案，让 HR 粘贴后立即核对提取出的会议号、链接与密码 */
function previewParseTencentInvite(raw: string) {
  const urlMatch = raw.match(/https?:\/\/(?:meeting\.tencent\.com|voovmeeting\.com)\/[^\s<>"'，。；]+/i)
  const codeMatch =
    raw.match(/(?:#?腾讯会议|会议号|Meeting\s*ID)\s*[：:\s]*(\d{3}[-\s]?\d{3}[-\s]?\d{3,4})/i) ??
    raw.match(/\b(\d{3}[-\s]\d{3}[-\s]\d{3,4})\b/)
  const pwdMatch = raw.match(/(?:会议密码|入会密码|密码|Passcode)\s*[：:\s]*([A-Za-z0-9]{4,12})/i)
  return {
    joinUrl: urlMatch ? urlMatch[0] : '',
    meetingCode: codeMatch ? codeMatch[1] : '',
    passcode: pwdMatch ? pwdMatch[1] : '',
  }
}

/** 将 Date 格式化为 datetime-local 控件所需的 YYYY-MM-DDTHH:mm */
function toDateTimeLocalValue(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 将 datetime-local 值转为后端展示所需的 YYYY-MM-DD HH:mm */
function formatScheduledLabel(localVal: string, offsetMinutes = 0): string {
  const normalized = localVal.replace(' ', 'T')
  const parsed = new Date(normalized)
  if (Number.isNaN(parsed.getTime())) return localVal.replace('T', ' ')
  const shifted = new Date(parsed.getTime() + offsetMinutes * 60_000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${shifted.getFullYear()}-${pad(shifted.getMonth() + 1)}-${pad(shifted.getDate())} ${pad(shifted.getHours())}:${pad(shifted.getMinutes())}`
}

export function BatchEmailDialog({
  open,
  mode,
  jobId,
  jobTitle,
  selectedCandidates,
  defaultRejectStage,
  defaultNote = '',
  onOpenChange,
  onCompleted,
}: BatchEmailDialogProps) {
  const { role, viewEpoch, showToast, setEmailOutboxDialogOpen } = useWorkbenchStore()

  // 约面表单状态（原生日期时间选择器，默认明天 15:00）
  const [scheduledAt, setScheduledAt] = React.useState(() => {
    const d = new Date(Date.now() + 24 * 3600 * 1000)
    d.setHours(15, 0, 0, 0)
    return toDateTimeLocalValue(d)
  })
  const [durationMinutes, setDurationMinutes] = React.useState(45)
  const [autoStagger, setAutoStagger] = React.useState(true)
  const [interviewerName, setInterviewerName] = React.useState('业务面试官')
  const [rawInviteText, setRawInviteText] = React.useState('')
  const [meetingCode, setMeetingCode] = React.useState('')
  const [meetingLink, setMeetingLink] = React.useState('')
  const [meetingPassword, setMeetingPassword] = React.useState('')
  const [customNote, setCustomNote] = React.useState('')

  // 婉拒表单状态（按候选人当前所处阶段自动分类，不让 HR 手工猜阶段）
  const [rejectSummary, setRejectSummary] = React.useState('')
  const [keepInTalentPool, setKeepInTalentPool] = React.useState(true)
  const [talentTagsInput, setTalentTagsInput] = React.useState('潜质不错,后续新岗优先')

  // 通过表单状态
  const [passFeedback, setPassFeedback] = React.useState('')

  const [isSending, setIsSending] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [sendResult, setSendResult] = React.useState<BatchEmailSendResponse | null>(null)

  React.useEffect(() => {
    if (open) {
      setErrorMsg(null)
      setSendResult(null)
      if (defaultNote) {
        if (mode === 'pass') setPassFeedback(defaultNote)
        else if (mode === 'reject') setRejectSummary(defaultNote)
        else if (mode === 'invite') setCustomNote(defaultNote)
      }
    }
  }, [open, mode, defaultNote])

  const parsedInvite = React.useMemo(() => previewParseTencentInvite(rawInviteText), [rawInviteText])
  const effectiveCode = meetingCode.trim() || parsedInvite.meetingCode
  const effectiveLink = meetingLink.trim() || parsedInvite.joinUrl
  const effectivePwd = meetingPassword.trim() || parsedInvite.passcode

  const candidateIds = selectedCandidates.map((c) => c.id)

  // 自动按每位候选人的真实招聘阶段分组（初筛 vs 面试后）
  const rejectGroups = React.useMemo(() => {
    const screeningIds: string[] = []
    const interviewIds: string[] = []
    for (const c of selectedCandidates) {
      const stage = c.pipelineStage ?? 'screened'
      if (defaultRejectStage === 'interview' || stage !== 'screened') {
        interviewIds.push(c.id)
      } else {
        screeningIds.push(c.id)
      }
    }
    return { screeningIds, interviewIds }
  }, [selectedCandidates, defaultRejectStage])

  // 多人约面时自动顺延排期预览（每人 durationMinutes + 15 分钟间隔）
  const staggeredSlots = React.useMemo(() => {
    const step = Math.max(15, durationMinutes) + 15
    return selectedCandidates.map((c, idx) => ({
      candidate: c,
      timeText: formatScheduledLabel(scheduledAt, autoStagger && selectedCandidates.length > 1 ? idx * step : 0),
    }))
  }, [selectedCandidates, scheduledAt, durationMinutes, autoStagger])

  const handleConfirmSend = async (forceResendOverride = false) => {
    if (!jobId || candidateIds.length === 0 || role !== 'hr_admin') return
    setErrorMsg(null)

    if (mode === 'invite' && !effectiveCode && !effectiveLink) {
      setErrorMsg('请粘贴腾讯会议邀请文案，或填写会议号 / 入会链接')
      return
    }

    setIsSending(true)
    try {
      let res: BatchEmailSendResponse
      if (mode === 'invite') {
        if (autoStagger && selectedCandidates.length > 1) {
          const mergedResults: BatchEmailSendResponse['results'] = []
          let deliveryMode: BatchEmailSendResponse['deliveryMode'] = 'simulated'
          for (const slot of staggeredSlots) {
            const single = await sendBatchInterviewInvite(
              jobId,
              {
                candidateIds: [slot.candidate.id],
                scheduledAt: slot.timeText,
                durationMinutes,
                interviewerName,
                rawInviteText,
                meetingCode: effectiveCode,
                meetingLink: effectiveLink,
                meetingPassword: effectivePwd,
                customNote,
                forceResend: forceResendOverride,
              },
              { roleMode: role, viewEpoch }
            )
            deliveryMode = single.deliveryMode
            mergedResults.push(...single.results)
          }
          res = {
            deliveryMode,
            totalRequested: selectedCandidates.length,
            sentCount: mergedResults.filter((r) => r.status === 'sent' || r.status === 'simulated_sent').length,
            skippedCount: mergedResults.filter((r) => r.status === 'skipped_duplicate' || r.status === 'skipped_no_email').length,
            failedCount: mergedResults.filter((r) => r.status === 'failed').length,
            results: mergedResults,
          }
        } else {
          res = await sendBatchInterviewInvite(
            jobId,
            {
              candidateIds,
              scheduledAt: formatScheduledLabel(scheduledAt, 0),
              durationMinutes,
              interviewerName,
              rawInviteText,
              meetingCode: effectiveCode,
              meetingLink: effectiveLink,
              meetingPassword: effectivePwd,
              customNote,
              forceResend: forceResendOverride,
            },
            { roleMode: role, viewEpoch }
          )
        }
      } else if (mode === 'reject') {
        const tags = talentTagsInput
          .split(/[,，、\s]+/)
          .map((t) => t.trim())
          .filter(Boolean)
        const calls: Array<Promise<BatchEmailSendResponse>> = []
        if (rejectGroups.screeningIds.length > 0) {
          calls.push(
            sendBatchRejectionEmail(
              jobId,
              {
                candidateIds: rejectGroups.screeningIds,
                stage: 'screening',
                summaryNote: rejectSummary,
                keepInTalentPool,
                talentTags: tags,
                forceResend: forceResendOverride,
              },
              { roleMode: role, viewEpoch }
            )
          )
        }
        if (rejectGroups.interviewIds.length > 0) {
          calls.push(
            sendBatchRejectionEmail(
              jobId,
              {
                candidateIds: rejectGroups.interviewIds,
                stage: 'interview',
                summaryNote: rejectSummary,
                keepInTalentPool,
                talentTags: tags,
                forceResend: forceResendOverride,
              },
              { roleMode: role, viewEpoch }
            )
          )
        }
        const responses = await Promise.all(calls)
        const mergedResults = responses.flatMap((r) => r.results)
        res = {
          deliveryMode: responses[0]?.deliveryMode ?? 'simulated',
          totalRequested: selectedCandidates.length,
          sentCount: responses.reduce((a, b) => a + b.sentCount, 0),
          skippedCount: responses.reduce((a, b) => a + b.skippedCount, 0),
          failedCount: responses.reduce((a, b) => a + b.failedCount, 0),
          results: mergedResults,
        }
      } else {
        res = await sendBatchInterviewPass(
          jobId,
          {
            candidateIds,
            feedbackNote: passFeedback,
            forceResend: forceResendOverride,
          },
          { roleMode: role, viewEpoch }
        )
      }

      setSendResult(res)
      showToast(
        `通知处理完成：已发送 ${res.sentCount} 份${res.skippedCount > 0 ? `，跳过 ${res.skippedCount} 份` : ''}${res.failedCount > 0 ? `，失败 ${res.failedCount} 份` : ''}`
      )
      onCompleted()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '邮件发送失败，请稍后重试')
    } finally {
      setIsSending(false)
    }
  }

  const titleMap: Record<BatchEmailMode, string> = {
    invite: '发送面试邀请邮件',
    reject: '发送礼貌婉拒通知',
    pass: '发送面试通过通知',
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[88vh] w-[680px] max-w-[95vw] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-accent-soft text-accent">
              <Mail className="h-4 w-4" aria-hidden="true" />
            </span>
            <span>{titleMap[mode]}</span>
          </DialogTitle>
          <DialogDescription>
            当前目标岗位「{jobTitle}」，已手动选中{' '}
            <strong className="font-semibold text-ink-primary tabular-nums">{selectedCandidates.length}</strong>{' '}
            位候选人，确认模板内容后由服务端执行投递并记录发件回执。
          </DialogDescription>
        </DialogHeader>

        {/* 已选候选人标签栏 */}
        <div className="flex flex-wrap gap-1.5 rounded-2xl border border-border-subtle bg-surface/80 p-3">
          {selectedCandidates.map((c) => (
            <Badge key={c.id} variant="neutral">
              {resolveCandidateName(c.realName, c.maskedName)} · {c.tier} ({Math.round(c.overrideScore ?? c.aiScore)}分)
            </Badge>
          ))}
        </div>

        {errorMsg && (
          <div className="rounded-2xl border border-danger-border bg-danger-bg px-3.5 py-2.5 text-xs text-danger-fg">
            {errorMsg}
          </div>
        )}

        {sendResult ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-success-border bg-success-bg px-3.5 py-3 text-xs text-success-fg">
              <span className="flex items-center gap-1.5 font-semibold tabular-nums">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>
                  发送回执（{sendResult.deliveryMode === 'smtp_qq' ? 'QQ 邮箱真实 SMTP' : '安全沙盒预演'}）：
                  成功 {sendResult.sentCount} · 跳过 {sendResult.skippedCount} · 失败 {sendResult.failedCount}
                </span>
              </span>
              <Button
                variant="glass"
                size="sm"
                onClick={() => {
                  onOpenChange(false)
                  setEmailOutboxDialogOpen(true)
                }}
              >
                去发件箱预览邮件
              </Button>
            </div>

            <div className="max-h-56 divide-y divide-border-subtle overflow-y-auto rounded-2xl border border-border-subtle bg-surface">
              {sendResult.results.map((item) => (
                <div key={item.candidateId} className="flex items-center justify-between gap-2 px-3.5 py-2.5 text-xs">
                  <div>
                    <span className="font-semibold text-ink-primary">{resolveCandidateName(item.realName, item.candidateCode)}</span>
                    <span className="ml-2 text-ink-muted">{item.recipientMasked}</span>
                    <div className="mt-0.5 text-[11px] text-ink-secondary">{item.message}</div>
                  </div>
                  <Badge
                    variant={
                      item.status === 'sent' || item.status === 'simulated_sent'
                        ? 'success'
                        : item.status === 'failed'
                          ? 'danger'
                          : 'warning'
                    }
                  >
                    {item.status === 'sent'
                      ? '已发送'
                      : item.status === 'simulated_sent'
                        ? '预演成功'
                        : item.status === 'failed'
                          ? '发送失败'
                          : '已跳过'}
                  </Badge>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-3.5 text-xs">
            {mode === 'invite' && (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-border-subtle bg-accent-soft/70 px-3.5 py-2.5">
                  <span className="flex items-center gap-1.5 text-ink-primary">
                    <Video className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                    <span>腾讯会议个人版：在客户端预定会议后，直接粘贴整段邀请文案即可自动识别会议号与链接</span>
                  </span>
                  <a
                    href="https://meeting.tencent.com/user-center/schedule"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 font-semibold text-accent hover:underline"
                  >
                    <span>去腾讯会议预约</span>
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </a>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label htmlFor="invite-time" className="mb-1.5 block font-medium text-ink-secondary">
                      {selectedCandidates.length > 1 && autoStagger ? '首场开始时间' : '面试时间'}
                    </label>
                    <div className="relative">
                      <Calendar className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
                      <input
                        id="invite-time"
                        type="datetime-local"
                        value={scheduledAt}
                        onChange={(e) => setScheduledAt(e.target.value)}
                        className="apple-input min-h-[38px] w-full pl-9 pr-2 text-xs tabular-nums"
                      />
                    </div>
                  </div>
                  <div>
                    <label htmlFor="invite-duration" className="mb-1.5 block font-medium text-ink-secondary">
                      面试时长（分钟）
                    </label>
                    <input
                      id="invite-duration"
                      type="number"
                      min={15}
                      max={240}
                      step={15}
                      value={durationMinutes}
                      onChange={(e) => setDurationMinutes(Number(e.target.value) || 45)}
                      className="apple-input min-h-[38px] w-full px-3 text-xs tabular-nums"
                    />
                  </div>
                  <div>
                    <label htmlFor="invite-interviewer" className="mb-1.5 block font-medium text-ink-secondary">
                      面试官称呼
                    </label>
                    <input
                      id="invite-interviewer"
                      type="text"
                      value={interviewerName}
                      onChange={(e) => setInterviewerName(e.target.value)}
                      className="apple-input min-h-[38px] w-full px-3 text-xs"
                    />
                  </div>
                </div>

                {selectedCandidates.length > 1 && (
                  <div className="space-y-2 rounded-2xl border border-border-subtle bg-surface/80 p-3">
                    <label className="flex cursor-pointer items-center gap-2 text-ink-primary">
                      <input
                        type="checkbox"
                        checked={autoStagger}
                        onChange={(e) => setAutoStagger(e.target.checked)}
                        className="h-4 w-4 accent-[#18181b]"
                      />
                      <span>按每人 {durationMinutes} 分钟自动顺延排期（场间预留 15 分钟，避免时间撞车）</span>
                    </label>
                    <div className="flex flex-wrap gap-1.5 pt-0.5 text-[11px] text-ink-secondary">
                      {staggeredSlots.map(({ candidate, timeText }) => (
                        <span
                          key={candidate.id}
                          className="rounded-md border border-border-subtle bg-canvas px-2 py-0.5 font-mono"
                        >
                          {resolveCandidateName(candidate.realName, candidate.maskedName)}：{timeText.slice(5)}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div>
                  <label htmlFor="invite-raw-paste" className="mb-1.5 block font-medium text-ink-secondary">
                    一键粘贴腾讯会议个人版邀请文案（自动提取会议号 / 链接 / 密码）
                  </label>
                  <textarea
                    id="invite-raw-paste"
                    rows={3}
                    value={rawInviteText}
                    onChange={(e) => setRawInviteText(e.target.value)}
                    placeholder="例如：点击链接入会：https://meeting.tencent.com/dm/xxxx  #腾讯会议：123-456-789  会议密码：8866"
                    className="apple-input w-full rounded-2xl p-3 text-xs leading-relaxed"
                  />
                  {(parsedInvite.meetingCode || parsedInvite.joinUrl) && (
                    <div className="mt-1.5 flex flex-wrap gap-2 text-[11px] text-success-fg">
                      <span>已智能识别：</span>
                      {parsedInvite.meetingCode && <span className="font-mono">会议号 {parsedInvite.meetingCode}</span>}
                      {parsedInvite.passcode && <span className="font-mono">密码 {parsedInvite.passcode}</span>}
                      {parsedInvite.joinUrl && <span className="max-w-xs truncate">{parsedInvite.joinUrl}</span>}
                    </div>
                  )}
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label htmlFor="invite-code" className="mb-1.5 block font-medium text-ink-secondary">
                      腾讯会议号（可覆盖）
                    </label>
                    <input
                      id="invite-code"
                      type="text"
                      value={meetingCode}
                      onChange={(e) => setMeetingCode(e.target.value)}
                      placeholder={parsedInvite.meetingCode || '123-456-789'}
                      className="apple-input min-h-[38px] w-full px-3 font-mono text-xs"
                    />
                  </div>
                  <div>
                    <label htmlFor="invite-link" className="mb-1.5 block font-medium text-ink-secondary">
                      入会链接（可覆盖）
                    </label>
                    <input
                      id="invite-link"
                      type="text"
                      value={meetingLink}
                      onChange={(e) => setMeetingLink(e.target.value)}
                      placeholder={parsedInvite.joinUrl || 'https://meeting.tencent.com/dm/...'}
                      className="apple-input min-h-[38px] w-full px-3 text-xs"
                    />
                  </div>
                  <div>
                    <label htmlFor="invite-pwd" className="mb-1.5 block font-medium text-ink-secondary">
                      入会密码（可选）
                    </label>
                    <input
                      id="invite-pwd"
                      type="text"
                      value={meetingPassword}
                      onChange={(e) => setMeetingPassword(e.target.value)}
                      placeholder={parsedInvite.passcode || '如 8866'}
                      className="apple-input min-h-[38px] w-full px-3 font-mono text-xs"
                    />
                  </div>
                </div>

                <div>
                  <label htmlFor="invite-note" className="mb-1.5 block font-medium text-ink-secondary">
                    给候选人的补充准备提示（可选，随邮件自动附带 .ics 日历附件）
                  </label>
                  <input
                    id="invite-note"
                    type="text"
                    value={customNote}
                    onChange={(e) => setCustomNote(e.target.value)}
                    placeholder="请提前 5 分钟进入腾讯会议并准备过往核心项目介绍"
                    className="apple-input min-h-[38px] w-full px-3.5 text-xs"
                  />
                </div>
              </>
            )}

            {mode === 'reject' && (
              <>
                <div className="rounded-xl border border-border-subtle bg-canvas/80 px-3.5 py-2 text-[11.5px] text-ink-secondary">
                  系统已按所选候选人当前所处阶段自动匹配婉拒话术：
                  {rejectGroups.screeningIds.length > 0 && ` 初筛阶段 ${rejectGroups.screeningIds.length} 人`}
                  {rejectGroups.screeningIds.length > 0 && rejectGroups.interviewIds.length > 0 && ' · '}
                  {rejectGroups.interviewIds.length > 0 && ` 面试后阶段 ${rejectGroups.interviewIds.length} 人`}
                </div>

                <div>
                  <label htmlFor="reject-summary" className="mb-1.5 block font-medium text-ink-secondary">
                    礼貌婉拒反馈摘要（留空将自动使用专业得体的默认摘要）
                  </label>
                  <textarea
                    id="reject-summary"
                    rows={3}
                    value={rejectSummary}
                    onChange={(e) => setRejectSummary(e.target.value)}
                    placeholder="例如：本次岗位侧重特定细分方向经验，您的综合背景已纳入公司人才库..."
                    className="apple-input w-full rounded-2xl p-3 text-xs leading-relaxed"
                  />
                </div>

                <label className="flex cursor-pointer items-center gap-2.5 rounded-2xl border border-border-subtle bg-surface/80 px-3.5 py-2.5">
                  <input
                    type="checkbox"
                    checked={keepInTalentPool}
                    onChange={(e) => setKeepInTalentPool(e.target.checked)}
                    className="h-4 w-4 accent-accent"
                  />
                  <span className="text-ink-primary">
                    同步沉淀至<strong>企业人才库</strong>（防止淘汰简历吃灰，支持后续新岗位通过向量一键复捞）
                  </span>
                </label>

                {keepInTalentPool && (
                  <div>
                    <label htmlFor="reject-tags" className="mb-1.5 block font-medium text-ink-secondary">
                      人才库沉淀标签（逗号分隔）
                    </label>
                    <input
                      id="reject-tags"
                      type="text"
                      value={talentTagsInput}
                      onChange={(e) => setTalentTagsInput(e.target.value)}
                      className="apple-input min-h-[38px] w-full px-3.5 text-xs"
                    />
                  </div>
                )}
              </>
            )}

            {mode === 'pass' && (
              <div>
                <label htmlFor="pass-note" className="mb-1.5 block font-medium text-ink-secondary">
                  面试通过评语与后续定薪安排（可选）
                </label>
                <textarea
                  id="pass-note"
                  rows={3}
                  value={passFeedback}
                  onChange={(e) => setPassFeedback(e.target.value)}
                  placeholder="例如：面试团队高度认可您的项目实战能力，HR 将于 2 个工作日内与您沟通定薪与入职时间。"
                  className="apple-input w-full rounded-2xl p-3 text-xs leading-relaxed"
                />
              </div>
            )}

          </div>
        )}

        <DialogFooter className="pt-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {sendResult ? '关闭' : '取消'}
          </Button>
          {sendResult && sendResult.skippedCount > 0 && (
            <Button
              variant="default"
              loading={isSending}
              onClick={() => void handleConfirmSend(true)}
            >
              向已通知过的候选人重发一遍
            </Button>
          )}
          {!sendResult && (
            <Button
              variant={mode === 'reject' ? 'danger' : 'primary'}
              loading={isSending}
              onClick={() => void handleConfirmSend(false)}
            >
              {isSending ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              <span>
                {mode === 'invite'
                  ? `确认发送 ${selectedCandidates.length} 封约面邮件`
                  : mode === 'reject'
                    ? `确认发送 ${selectedCandidates.length} 封婉拒邮件`
                    : `确认发送 ${selectedCandidates.length} 封通过邮件`}
              </span>
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
