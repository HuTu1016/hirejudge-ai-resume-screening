import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Mail, Paperclip, RefreshCw } from 'lucide-react'
import { fetchEmailOutbox } from '@/api/hirejudge'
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
import type { EmailOutboxItem } from '@/types/hirejudge'

const EMAIL_TYPE_LABEL: Record<EmailOutboxItem['emailType'], string> = {
  interview_invite: '腾讯会议约面',
  screening_reject: '初筛婉拒',
  interview_pass: '面试通过',
  interview_reject: '面试婉拒',
  offer_letter: '正式电子 Offer',
  approval_remind: '审批催办提醒',
}

export function EmailOutboxDialog() {
  const { role, viewEpoch, emailOutboxDialogOpen, setEmailOutboxDialogOpen } = useWorkbenchStore()
  const [selectedId, setSelectedId] = React.useState<string | null>(null)

  const outboxQuery = useQuery({
    queryKey: ['emailOutbox', viewEpoch],
    enabled: emailOutboxDialogOpen && role === 'hr_admin',
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchEmailOutbox(null, { signal, roleMode: role, viewEpoch }),
  })

  const items = outboxQuery.data ?? []
  const activeItem = items.find((i) => i.id === selectedId) ?? items[0] ?? null

  return (
    <Dialog open={emailOutboxDialogOpen} onOpenChange={setEmailOutboxDialogOpen}>
      <DialogContent className="flex h-[84vh] max-w-5xl flex-col overflow-hidden">
        <DialogHeader className="shrink-0">
          <div className="flex items-center justify-between gap-2 pr-6">
            <div>
              <DialogTitle className="flex items-center gap-2">
                <Mail className="h-4 w-4 text-accent" aria-hidden="true" />
                <span>QQ 邮箱发件记录箱（含安全沙盒渲染预览）</span>
              </DialogTitle>
              <DialogDescription>
                所有收件人邮箱均经服务端脱敏展示；配置 QQ 邮箱授权码并关闭 <code>SMTP_DRY_RUN</code> 后自动切换真实投递。
              </DialogDescription>
            </div>
            <Button
              variant="default"
              size="sm"
              loading={outboxQuery.isFetching}
              onClick={() => void outboxQuery.refetch()}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>刷新</span>
            </Button>
          </div>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-hidden md:grid-cols-[340px_1fr]">
          {/* 左侧发件记录列表 */}
          <div className="overflow-y-auto rounded-card border border-border-subtle bg-canvas">
            {items.length === 0 ? (
              <div className="p-6 text-center text-xs text-ink-muted">
                {outboxQuery.isLoading ? '正在加载发件记录...' : '暂无发件记录，请先勾选候选人手动触发发送约面、婉拒或 Offer 邮件。'}
              </div>
            ) : (
              <div className="divide-y divide-border-subtle">
                {items.map((item) => {
                  const selected = activeItem?.id === item.id
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setSelectedId(item.id)}
                      className={`w-full px-3.5 py-2.5 text-left transition-colors ${
                        selected ? 'bg-accent-soft' : 'bg-surface hover:bg-surface-hover'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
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
                            ? 'QQ实发'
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

          {/* 右侧邮件渲染预览（iframe srcDoc 沙盒隔离，杜绝 XSS） */}
          <div className="flex min-h-0 flex-col overflow-hidden rounded-card border border-border-subtle bg-surface">
            {activeItem ? (
              <>
                <div className="shrink-0 space-y-1 border-b border-border-subtle bg-canvas px-4 py-3 text-xs">
                  <div className="font-semibold text-ink-primary">{activeItem.subject}</div>
                  <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink-secondary">
                    <span>收件人（脱敏）：<code className="font-mono">{activeItem.recipientMasked}</code></span>
                    <span>操作人：{activeItem.operatorUsername}</span>
                    {activeItem.attachmentName && <span>附件：{activeItem.attachmentName}</span>}
                  </div>
                </div>
                <iframe
                  title="邮件正文预览"
                  sandbox=""
                  srcDoc={activeItem.bodyHtml}
                  className="h-full w-full flex-1 border-0 bg-white"
                />
              </>
            ) : (
              <div className="flex flex-1 items-center justify-center text-xs text-ink-muted">
                选择左侧任意邮件记录即可预览完整渲染效果
              </div>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
