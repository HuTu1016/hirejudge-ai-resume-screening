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

export function BatchEmailDialog({
  open,
  mode,
  jobId,
  jobTitle,
  selectedCandidates,
  defaultRejectStage = 'screening',
  onOpenChange,
  onCompleted,
}: BatchEmailDialogProps) {
  const { role, viewEpoch, showToast, setEmailOutboxDialogOpen } = useWorkbenchStore()

  // 约面表单状态（默认预填明天 15:00）
  const [scheduledAt, setScheduledAt] = React.useState(() => {
    const d = new Date(Date.now() + 24 * 3600 * 1000)
    const pad = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} 15:00`
  })
  const [durationMinutes, setDurationMinutes] = React.useState(45)
  const [interviewerName, setInterviewerName] = React.useState('业务一面官')
  const [rawInviteText, setRawInviteText] = React.useState('')
  const [meetingCode, setMeetingCode] = React.useState('')
  const [meetingLink, setMeetingLink] = React.useState('')
  const [meetingPassword, setMeetingPassword] = React.useState('')
  const [customNote, setCustomNote] = React.useState('')

  // 婉拒表单状态
  const [rejectStage, setRejectStage] = React.useState<'screening' | 'interview'>(defaultRejectStage)
  const [rejectSummary, setRejectSummary] = React.useState('')
  const [keepInTalentPool, setKeepInTalentPool] = React.useState(true)
  const [talentTagsInput, setTalentTagsInput] = React.useState('潜质不错,后续新岗优先')

  // 通过表单状态
  const [passFeedback, setPassFeedback] = React.useState('')

  const [forceResend, setForceResend] = React.useState(false)
  const [isSending, setIsSending] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [sendResult, setSendResult] = React.useState<BatchEmailSendResponse | null>(null)

  React.useEffect(() => {
    if (open) {
      setRejectStage(defaultRejectStage)
      setErrorMsg(null)
      setSendResult(null)
    }
  }, [open, mode, defaultRejectStage])

  const parsedInvite = React.useMemo(() => previewParseTencentInvite(rawInviteText), [rawInviteText])
  const effectiveCode = meetingCode.trim() || parsedInvite.meetingCode
  const effectiveLink = meetingLink.trim() || parsedInvite.joinUrl
  const effectivePwd = meetingPassword.trim() || parsedInvite.passcode

  const candidateIds = selectedCandidates.map((c) => c.id)

  const handleConfirmSend = async () => {
    if (!jobId || candidateIds.length === 0 || role !== 'hr_admin') return
    setErrorMsg(null)

    if (mode === 'invite' && !effectiveCode && !effectiveLink) {
      setErrorMsg('请粘贴腾讯会议个人版邀请文案，或至少填写腾讯会议号 / 入会链接')
      return
    }

    setIsSending(true)
    try {
      let res: BatchEmailSendResponse
      if (mode === 'invite') {
        res = await sendBatchInterviewInvite(
          jobId,
          {
            candidateIds,
            scheduledAt,
            durationMinutes,
            interviewerName,
            rawInviteText,
            meetingCode: effectiveCode,
            meetingLink: effectiveLink,
            meetingPassword: effectivePwd,
            customNote,
            forceResend,
          },
          { roleMode: role, viewEpoch }
        )
      } else if (mode === 'reject') {
        const tags = talentTagsInput
          .split(/[,，、\s]+/)
          .map((t) => t.trim())
          .filter(Boolean)
        res = await sendBatchRejectionEmail(
          jobId,
          {
            candidateIds,
            stage: rejectStage,
            summaryNote: rejectSummary,
            keepInTalentPool,
            talentTags: tags,
            forceResend,
          },
          { roleMode: role, viewEpoch }
        )
      } else {
        res = await sendBatchInterviewPass(
          jobId,
          {
            candidateIds,
            feedbackNote: passFeedback,
            forceResend,
          },
          { roleMode: role, viewEpoch }
        )
      }

      setSendResult(res)
      showToast(
        `批量处理完成：发送/预演 ${res.sentCount} 份，跳过 ${res.skippedCount} 份，失败 ${res.failedCount} 份`
      )
      onCompleted()
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '邮件发送请求失败')
    } finally {
      setIsSending(false)
    }
  }

  const titleMap: Record<BatchEmailMode, string> = {
    invite: '人工批量发送腾讯会议约面邮件（QQ 邮箱）',
    reject: '人工批量发送婉拒摘要邮件并沉淀人才库',
    pass: '人工批量发送面试通过结果邮件',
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
                      约面时间点
                    </label>
                    <div className="relative">
                      <Calendar className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
                      <input
                        id="invite-time"
                        type="text"
                        value={scheduledAt}
                        onChange={(e) => setScheduledAt(e.target.value)}
                        placeholder="2026-12-03 15:00"
                        className="apple-input min-h-[38px] w-full pl-9 pr-3 text-xs tabular-nums"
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
                <div className="flex items-center gap-3">
                  <span className="font-medium text-ink-secondary">婉拒阶段</span>
                  <div className="apple-segmented inline-flex items-center gap-0.5" role="group" aria-label="婉拒阶段">
                    <button
                      type="button"
                      aria-pressed={rejectStage === 'screening'}
                      onClick={() => setRejectStage('screening')}
                      className={`apple-segmented-item min-h-[28px] px-3 py-1 text-xs font-medium ${
                        rejectStage === 'screening' ? 'font-semibold text-ink-primary' : 'text-ink-secondary'
                      }`}
                    >
                      初筛婉拒
                    </button>
                    <button
                      type="button"
                      aria-pressed={rejectStage === 'interview'}
                      onClick={() => setRejectStage('interview')}
                      className={`apple-segmented-item min-h-[28px] px-3 py-1 text-xs font-medium ${
                        rejectStage === 'interview' ? 'font-semibold text-ink-primary' : 'text-ink-secondary'
                      }`}
                    >
                      面试后婉拒
                    </button>
                  </div>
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

            <label className="flex cursor-pointer items-center gap-2 text-[11px] text-ink-secondary">
              <input
                type="checkbox"
                checked={forceResend}
                onChange={(e) => setForceResend(e.target.checked)}
                className="h-3.5 w-3.5 accent-accent"
              />
              <span>忽略幂等防重保护，对已发过同类邮件的候选人强制重新发送</span>
            </label>
          </div>
        )}

        <DialogFooter className="pt-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            {sendResult ? '关闭' : '取消'}
          </Button>
          {!sendResult && (
            <Button
              variant={mode === 'reject' ? 'danger' : 'primary'}
              loading={isSending}
              onClick={() => void handleConfirmSend()}
            >
              {isSending ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              <span>
                {mode === 'invite'
                  ? `人工确认发送 ${selectedCandidates.length} 封约面邮件`
                  : mode === 'reject'
                    ? `人工确认发送 ${selectedCandidates.length} 封婉拒邮件`
                    : `人工确认发送 ${selectedCandidates.length} 封通过邮件`}
              </span>
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
