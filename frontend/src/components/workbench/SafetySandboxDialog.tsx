import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ShieldCheck, ShieldAlert, Plus, Trash2, FileText } from 'lucide-react'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { formatCandidateLabel } from '@/utils/formatters'
import { ApiError } from '@/api/client'
import {
  createSafetyRule,
  deleteSafetyRule,
  fetchPiiAuditLogs,
  fetchSafetyRules,
  previewSafetyRules,
} from '@/api/hirejudge'
import type { SafetyPreviewResult } from '@/types/hirejudge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

type SafetyTab = 'sandbox' | 'lexicon' | 'audit'

export function SafetySandboxDialog() {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    activeJobId,
    safetyDialogOpen,
    setSafetyDialogOpen,
    showToast,
  } = useWorkbenchStore()

  const [tab, setTab] = React.useState<SafetyTab>('sandbox')

  // Tab 1: 沙箱状态
  const [sampleText, setSampleText] = React.useState('')
  const [redlineRaw, setRedlineRaw] = React.useState('')
  const [customMaskRaw, setCustomMaskRaw] = React.useState('')
  const [isTesting, setIsTesting] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [result, setResult] = React.useState<SafetyPreviewResult | null>(null)

  // Tab 2: 双轨词库新增状态
  const [newTrack, setNewTrack] = React.useState<'privacy_mask' | 'risk_redline'>('privacy_mask')
  const [newKeyword, setNewKeyword] = React.useState('')
  const [newNote, setNewNote] = React.useState('')
  const [isAddingRule, setIsAddingRule] = React.useState(false)
  const [ruleErrorMsg, setRuleErrorMsg] = React.useState<string | null>(null)

  const rulesQuery = useQuery({
    queryKey: ['safetyRules'],
    enabled: safetyDialogOpen && tab === 'lexicon',
    queryFn: ({ signal }) => fetchSafetyRules({ signal, roleMode: role, viewEpoch }),
  })

  const auditQuery = useQuery({
    queryKey: ['piiAuditLogs', activeJobId, role, viewEpoch],
    enabled: safetyDialogOpen && tab === 'audit' && role === 'hr_admin',
    queryFn: ({ signal }) => fetchPiiAuditLogs(activeJobId, { signal, roleMode: role, viewEpoch }),
  })

  const handlePreview = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (!sampleText.trim()) {
      setErrorMsg('请输入待检验的文本样本文案')
      return
    }

    const splitWords = (raw: string) =>
      raw
        .split(/[\n,，]+/)
        .map((s) => s.trim())
        .filter(Boolean)

    setIsTesting(true)
    try {
      const res = await previewSafetyRules(
        {
          sampleText: sampleText.trim(),
          redlineWords: splitWords(redlineRaw),
          customMaskWords: splitWords(customMaskRaw),
        },
        { roleMode: role, viewEpoch }
      )
      setResult(res)
    } catch (err) {
      setResult(null)
      if (err instanceof ApiError && err.status === 422) {
        setErrorMsg(`白名单保护拦截：${err.message}`)
      } else {
        setErrorMsg(err instanceof Error ? err.message : '规则预览请求失败')
      }
    } finally {
      setIsTesting(false)
    }
  }

  const handleAddRule = async (e: React.FormEvent) => {
    e.preventDefault()
    setRuleErrorMsg(null)
    if (!newKeyword.trim()) {
      setRuleErrorMsg('请输入词条内容')
      return
    }
    setIsAddingRule(true)
    try {
      await createSafetyRule(
        {
          ruleTrack: newTrack,
          keyword: newKeyword.trim(),
          note: newNote.trim(),
        },
        { roleMode: role, viewEpoch }
      )
      setNewKeyword('')
      setNewNote('')
      await queryClient.invalidateQueries({ queryKey: ['safetyRules'] })
      showToast('已新增双轨安全词库规则')
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setRuleErrorMsg(`白名单护盾拦截 (HTTP 422)：${err.message}`)
      } else {
        setRuleErrorMsg(err instanceof Error ? err.message : '新增词条失败')
      }
    } finally {
      setIsAddingRule(false)
    }
  }

  const handleDeleteRule = async (ruleId: string) => {
    try {
      await deleteSafetyRule(ruleId, { roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['safetyRules'] })
      showToast('已移除该条词库规则')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '删除规则失败')
    }
  }

  const rules = rulesQuery.data ?? []
  const auditLogs = auditQuery.data ?? []

  return (
    <Dialog open={safetyDialogOpen} onOpenChange={setSafetyDialogOpen}>
      <DialogContent className="w-[680px] max-w-[95vw]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <span>隐私安全舱：双轨脱敏沙箱与不可篡改合规审计</span>
          </DialogTitle>
          <DialogDescription>
            管理隐私屏蔽词库与风控红线词，高校名称与专业技能词汇受白名单护盾保护；所有实名查看与人工校准均永久留痕。
          </DialogDescription>
        </DialogHeader>

        <div className="flex gap-1.5 border-b border-border-subtle pb-2">
          <button
            type="button"
            onClick={() => setTab('sandbox')}
            className={cn(
              'rounded-control px-3 py-1.5 text-xs font-semibold transition-colors',
              tab === 'sandbox'
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-surface-hover hover:text-ink-primary'
            )}
          >
            规则检验沙箱
          </button>
          <button
            type="button"
            onClick={() => setTab('lexicon')}
            className={cn(
              'rounded-control px-3 py-1.5 text-xs font-semibold transition-colors',
              tab === 'lexicon'
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-surface-hover hover:text-ink-primary'
            )}
          >
            双轨词库管理
          </button>
          <button
            type="button"
            onClick={() => setTab('audit')}
            className={cn(
              'rounded-control px-3 py-1.5 text-xs font-semibold transition-colors',
              tab === 'audit'
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-surface-hover hover:text-ink-primary'
            )}
          >
            合规审计日志
          </button>
        </div>

        {tab === 'sandbox' && (
          <form onSubmit={handlePreview} className="space-y-3">
            {errorMsg && (
              <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>{errorMsg}</span>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="sandbox-redlines"
                  className="mb-1 block text-xs font-medium text-ink-secondary"
                >
                  测试红线词（保留原文并触发预警）
                </label>
                <input
                  id="sandbox-redlines"
                  type="text"
                  value={redlineRaw}
                  onChange={(e) => setRedlineRaw(e.target.value)}
                  placeholder="例如：竞业限制协议, 简历造假"
                  className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
                />
              </div>

              <div>
                <label
                  htmlFor="sandbox-masks"
                  className="mb-1 block text-xs font-medium text-ink-secondary"
                >
                  自定义隐私掩码词（替换为 [已屏蔽]）
                </label>
                <input
                  id="sandbox-masks"
                  type="text"
                  value={customMaskRaw}
                  onChange={(e) => setCustomMaskRaw(e.target.value)}
                  placeholder="例如：星辰机密代号（输入 Python 或中山大学将触发 422 拦截）"
                  className="h-9 w-full rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="sandbox-sample"
                className="mb-1 block text-xs font-medium text-ink-secondary"
              >
                测试文本片段
              </label>
              <textarea
                id="sandbox-sample"
                rows={4}
                value={sampleText}
                onChange={(e) => setSampleText(e.target.value)}
                placeholder="粘贴候选人简历片段、联系方式或拟测注入语句..."
                className="w-full rounded-control border border-border-control bg-surface p-2.5 text-xs text-ink-primary"
              />
            </div>

            {result && (
              <div className="space-y-2 rounded-card border border-border-subtle bg-canvas p-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-ink-primary">
                    清洗与脱敏结果（已剥离 {result.maskedTokensCount} 处敏感词元）
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {result.matchedRedlines.length === 0 ? (
                      <Badge variant="success">未触发红线</Badge>
                    ) : (
                      result.matchedRedlines.map((word) => (
                        <Badge key={word} variant="danger">
                          命中：{word}
                        </Badge>
                      ))
                    )}
                  </div>
                </div>
                <pre className="wrap-anywhere whitespace-pre-wrap rounded-control border border-border-subtle bg-surface p-2.5 font-mono text-xs text-ink-primary">
                  {result.annotatedText}
                </pre>
              </div>
            )}

            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setSafetyDialogOpen(false)}>
                关闭
              </Button>
              <Button type="submit" variant="primary" loading={isTesting}>
                执行规则检验
              </Button>
            </DialogFooter>
          </form>
        )}

        {tab === 'lexicon' && (
          <div className="space-y-3">
            {ruleErrorMsg && (
              <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>{ruleErrorMsg}</span>
              </div>
            )}

            <form onSubmit={handleAddRule} className="grid gap-2 sm:grid-cols-12">
              <select
                aria-label="词条轨道类型"
                value={newTrack}
                onChange={(e) => setNewTrack(e.target.value as 'privacy_mask' | 'risk_redline')}
                className="h-9 rounded-control border border-border-control bg-surface px-2.5 text-xs text-ink-primary sm:col-span-3"
              >
                <option value="privacy_mask">隐私屏蔽词</option>
                <option value="risk_redline">风控红线词</option>
              </select>
              <input
                type="text"
                aria-label="新增词条关键字"
                value={newKeyword}
                onChange={(e) => setNewKeyword(e.target.value)}
                placeholder="输入词条（受白名单护盾校验）"
                className="h-9 rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary sm:col-span-4"
              />
              <input
                type="text"
                aria-label="备注说明"
                value={newNote}
                onChange={(e) => setNewNote(e.target.value)}
                placeholder="备注说明（选填）"
                className="h-9 rounded-control border border-border-control bg-surface px-3 text-xs text-ink-primary sm:col-span-3"
              />
              <Button
                type="submit"
                variant="primary"
                size="sm"
                loading={isAddingRule}
                className="h-9 gap-1 sm:col-span-2"
              >
                <Plus className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>添加</span>
              </Button>
            </form>

            <div className="max-h-60 overflow-y-auto rounded-card border border-border-subtle bg-canvas p-2.5">
              {rules.length === 0 ? (
                <div className="py-6 text-center text-xs text-ink-muted">
                  当前暂无自定义词条，系统默认启用多维隐私脱敏与公平性偏见清洗
                </div>
              ) : (
                <div className="space-y-1.5">
                  {rules.map((r) => (
                    <div
                      key={r.id}
                      className="flex items-center justify-between rounded-control border border-border-subtle bg-surface px-3 py-2 text-xs"
                    >
                      <div className="flex items-center gap-2">
                        <Badge variant={r.ruleTrack === 'risk_redline' ? 'danger' : 'neutral'}>
                          {r.ruleTrack === 'risk_redline' ? '风控红线' : '隐私屏蔽'}
                        </Badge>
                        <span className="font-semibold text-ink-primary">{r.keyword}</span>
                        {r.note && <span className="text-ink-muted">· {r.note}</span>}
                      </div>
                      <Button
                        type="button"
                        size="icon"
                        variant="ghost"
                        aria-label={`删除词条 ${r.keyword}`}
                        onClick={() => void handleDeleteRule(r.id)}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-danger-fg" strokeWidth={1.75} aria-hidden="true" />
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {tab === 'audit' && (
          <div className="space-y-3">
            <div className="max-h-64 overflow-y-auto rounded-card border border-border-subtle bg-canvas p-2.5">
              {auditLogs.length === 0 ? (
                <div className="py-6 text-center text-xs text-ink-muted">
                  当前岗位暂无敏感操作审计记录（实名查看、全量导出与人工校准均自动写入此表）
                </div>
              ) : (
                <div className="space-y-1.5">
                  {auditLogs.map((log) => (
                    <div
                      key={log.id}
                      className="flex items-start justify-between gap-2 rounded-control border border-border-subtle bg-surface px-3 py-2 text-xs"
                    >
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-2">
                          <FileText className="h-3.5 w-3.5 text-accent" strokeWidth={1.75} aria-hidden="true" />
                          <span className="font-semibold text-ink-primary">{log.action}</span>
                          {log.candidateCode && (
                            <Badge variant="neutral">{formatCandidateLabel(log.candidateCode)}</Badge>
                          )}
                          <Badge variant="admin">纪元 #{log.viewEpoch}</Badge>
                        </div>
                        <div className="text-ink-secondary">{log.reason}</div>
                      </div>
                      <span className="tabular-nums-strict shrink-0 text-[11px] text-ink-muted">
                        {log.createdAt.slice(0, 19).replace('T', ' ')}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
