import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  FileText,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { ApiError } from '@/api/client'
import {
  createSafetyRule,
  deleteSafetyRule,
  fetchPiiAuditLogs,
  fetchSafetyRules,
  previewSafetyRules,
} from '@/api/hirejudge'
import { useWorkbenchStore, type GovernanceTab } from '@/stores/workbench-store'
import { formatCandidateLabel, formatDisplayText } from '@/utils/formatters'
import type { SafetyPreviewResult } from '@/types/hirejudge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

const AUDIT_ACTION_LABELS: Record<string, string> = {
  unlock_pii: '查看实名联系信息',
  export_unmasked_excel: '导出实名表格',
  score_override: '人工校准评分',
  score_override_reset: '恢复 AI 初评得分',
  force_rescreen: '隔离文档重新筛选',
  send_interview_invite: '发送面试邀请邮件',
  send_rejection_email: '发送婉拒通知邮件',
  send_interview_result: '发送面试结果通知',
  talent_pool_revive: '人才库跨岗复捞',
  offer_create: '发起录用定薪审批',
  offer_approve: '审批通过 Offer',
  offer_reject: '驳回 Offer 审批',
  offer_remind: '催办 Offer 审批',
  offer_send_email: '发送正式 Offer 邮件',
  copilot_query: '智能助手高敏检索',
  agent_action_execute: '智能助手执行写操作',
  agent_action_undo: '撤销智能助手操作',
  execution_mode_change: '切换执行权限模式',
  agent_web_search: '智能助手联网调研',
}

/** 一级全屏视图：企业隐私合规与安全审计中心（已移除算法研发评测面板） */
export function GovernanceAndEvalView() {
  const queryClient = useQueryClient()
  const { role, systemRole, viewEpoch, activeJobId, governanceTab, setGovernanceTab, showToast } =
    useWorkbenchStore()
  const isSysAdmin = role === 'hr_admin' && systemRole === 'admin'

  // 沙盒演练状态
  const [sampleText, setSampleText] = React.useState('')
  const [redlineRaw, setRedlineRaw] = React.useState('')
  const [customMaskRaw, setCustomMaskRaw] = React.useState('')
  const [isTesting, setIsTesting] = React.useState(false)
  const [errorMsg, setErrorMsg] = React.useState<string | null>(null)
  const [result, setResult] = React.useState<SafetyPreviewResult | null>(null)

  // 双轨词库新增
  const [newTrack, setNewTrack] = React.useState<'privacy_mask' | 'risk_redline'>('privacy_mask')
  const [newKeyword, setNewKeyword] = React.useState('')
  const [newNote, setNewNote] = React.useState('')
  const [isAddingRule, setIsAddingRule] = React.useState(false)
  const [ruleErrorMsg, setRuleErrorMsg] = React.useState<string | null>(null)

  // 延迟可撤销删除词条状态
  const [hiddenRuleIds, setHiddenRuleIds] = React.useState<string[]>([])
  const pendingRuleTimers = React.useRef<Map<string, number>>(new Map())

  React.useEffect(() => {
    const timers = pendingRuleTimers.current
    return () => {
      for (const t of timers.values()) window.clearTimeout(t)
      timers.clear()
    }
  }, [])

  const rulesQuery = useQuery({
    queryKey: ['safetyRules'],
    enabled: governanceTab === 'lexicon',
    queryFn: ({ signal }) => fetchSafetyRules({ signal, roleMode: role, viewEpoch }),
  })

  const auditQuery = useQuery({
    queryKey: ['piiAuditLogs', activeJobId, role, viewEpoch],
    enabled: governanceTab === 'audit' && isSysAdmin,
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchPiiAuditLogs(activeJobId, { signal, roleMode: role, viewEpoch }),
  })

  const handlePreview = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    if (!sampleText.trim()) {
      setErrorMsg('请输入待测试的简历文本片段')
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
        setErrorMsg(`高校名称与通用专业技能词受公平评估保护，不可设为屏蔽词：${err.message}`)
      } else {
        setErrorMsg(err instanceof Error ? err.message : '脱敏预览暂时失败，请稍后重试')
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
      showToast('已添加安全词库规则')
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        setRuleErrorMsg(`高校名称与通用专业技能词受公平评估保护，不可设为屏蔽词：${err.message}`)
      } else {
        setRuleErrorMsg(err instanceof Error ? err.message : '添加词条失败，请稍后重试')
      }
    } finally {
      setIsAddingRule(false)
    }
  }

  const handleDeleteRule = (ruleId: string, keyword: string) => {
    if (pendingRuleTimers.current.has(ruleId)) return
    setHiddenRuleIds((prev) => (prev.includes(ruleId) ? prev : [...prev, ruleId]))
    const timer = window.setTimeout(async () => {
      pendingRuleTimers.current.delete(ruleId)
      try {
        await deleteSafetyRule(ruleId, { roleMode: role, viewEpoch })
        await queryClient.invalidateQueries({ queryKey: ['safetyRules'] })
      } catch (err) {
        setHiddenRuleIds((prev) => prev.filter((id) => id !== ruleId))
        showToast(err instanceof Error ? err.message : '删除规则失败')
      }
    }, 6000)
    pendingRuleTimers.current.set(ruleId, timer)
    showToast(`已移除词条「${keyword}」`, {
      durationMs: 6000,
      action: {
        label: '撤销',
        onAction: () => {
          const t = pendingRuleTimers.current.get(ruleId)
          if (t) {
            window.clearTimeout(t)
            pendingRuleTimers.current.delete(ruleId)
          }
          setHiddenRuleIds((prev) => prev.filter((id) => id !== ruleId))
          showToast(`已恢复词条「${keyword}」`)
        },
      },
    })
  }

  const rules = (rulesQuery.data ?? []).filter((r) => !hiddenRuleIds.includes(r.id))
  const auditLogs = auditQuery.data ?? []

  const tabs: Array<{ id: GovernanceTab; label: string }> = [
    { id: 'audit', label: '操作审计日志' },
    { id: 'lexicon', label: '屏蔽与红线词库' },
    { id: 'sandbox', label: '脱敏效果测试' },
  ]

  return (
    <div className="flex-1 overflow-y-auto px-5 py-6 sm:px-8">
      <div className="mx-auto max-w-[1200px] space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-soft text-accent">
                <ShieldCheck className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
              </span>
              <h1 className="text-xl font-semibold tracking-tight text-ink-primary sm:text-2xl">
                安全与合规中心
              </h1>
            </div>
            <p className="text-xs text-ink-muted">
              查看不可篡改的敏感操作留痕、维护送模隐私屏蔽词与风险提示词，并在线预览脱敏效果。
            </p>
          </div>

          <div role="tablist" aria-label="安全与合规功能切换" className="apple-segmented inline-flex flex-wrap gap-0.5">
            {tabs.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={governanceTab === t.id}
                onClick={() => setGovernanceTab(t.id)}
                className={cn(
                  'apple-segmented-item min-h-[30px] px-3.5 py-1 text-xs font-medium',
                  governanceTab === t.id ? 'text-ink-primary font-semibold' : 'text-ink-secondary'
                )}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>

        {/* ==================== TAB 1：操作审计日志 ==================== */}
        {governanceTab === 'audit' && isSysAdmin && (
          <section className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-ink-primary">关键操作审计日志</h2>
                <p className="mt-0.5 text-xs text-ink-muted">
                  只追加、不可篡改记录，完整留痕人工调分、实名导出、外发邮件、人才库复捞与 Offer 审批等关键动作。
                </p>
              </div>
              <Button
                variant="default"
                size="sm"
                className="rounded-full"
                loading={auditQuery.isFetching}
                onClick={() => void auditQuery.refetch()}
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>刷新日志</span>
              </Button>
            </div>

            {auditLogs.length === 0 ? (
              <div className="rounded-card border border-dashed border-border-control bg-canvas/60 py-12 text-center text-xs text-ink-muted">
                当前岗位暂无敏感操作审计记录
              </div>
            ) : (
              <div className="divide-y divide-border-subtle overflow-hidden rounded-card border border-border-subtle">
                {auditLogs.map((log) => (
                  <div
                    key={log.id}
                    className="flex flex-wrap items-start justify-between gap-3 bg-surface px-4 py-3 text-xs transition-colors hover:bg-surface-hover"
                  >
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <FileText className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                        <span className="font-semibold text-ink-primary">
                          {AUDIT_ACTION_LABELS[log.action] ?? log.action}
                        </span>
                        {log.operatorName && <Badge variant="neutral">经办人：{log.operatorName}</Badge>}
                        {log.candidateCode && <Badge variant="neutral">{formatCandidateLabel(log.candidateCode)}</Badge>}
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
          </section>
        )}

        {/* ==================== TAB 2：屏蔽与红线词库 ==================== */}
        {governanceTab === 'lexicon' && (
          <section className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card">
            <div>
              <h2 className="text-sm font-semibold text-ink-primary">全局隐私屏蔽词与风险提示词库</h2>
              <p className="mt-0.5 text-xs text-ink-muted">
                为保证筛选公平，高校名称与通用专业技能词受保护，不可设为屏蔽词或风险词。
              </p>
            </div>

            {ruleErrorMsg && (
              <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-3 text-xs text-danger-fg">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{ruleErrorMsg}</span>
              </div>
            )}

            {isSysAdmin && (
              <form onSubmit={handleAddRule} className="grid gap-2.5 sm:grid-cols-12">
                <select
                  aria-label="词条类型"
                  value={newTrack}
                  onChange={(e) => setNewTrack(e.target.value as 'privacy_mask' | 'risk_redline')}
                  className="apple-input min-h-[38px] px-3 text-xs sm:col-span-3"
                >
                  <option value="privacy_mask">隐私屏蔽词（送模替换为 [已屏蔽]）</option>
                  <option value="risk_redline">风险提示词（保留原文并高亮预警）</option>
                </select>
                <input
                  type="text"
                  aria-label="新增词条关键字"
                  value={newKeyword}
                  onChange={(e) => setNewKeyword(e.target.value)}
                  placeholder="输入自定义关键词"
                  className="apple-input min-h-[38px] px-3 text-xs sm:col-span-4"
                />
                <input
                  type="text"
                  aria-label="备注说明"
                  value={newNote}
                  onChange={(e) => setNewNote(e.target.value)}
                  placeholder="备注说明（选填）"
                  className="apple-input min-h-[38px] px-3 text-xs sm:col-span-3"
                />
                <Button type="submit" variant="primary" loading={isAddingRule} className="sm:col-span-2">
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>添加规则</span>
                </Button>
              </form>
            )}

            <div className="rounded-card border border-border-subtle bg-canvas/60 p-3">
              {rules.length === 0 ? (
                <div className="py-10 text-center text-xs text-ink-muted">
                  当前暂无自定义词条，系统已默认开启姓名、手机、邮箱与证件号自动脱敏。
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                  {rules.map((r) => (
                    <div
                      key={r.id}
                      className="flex items-center justify-between gap-2 rounded-control border border-border-subtle bg-surface px-3.5 py-2.5 text-xs"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <Badge variant={r.ruleTrack === 'risk_redline' ? 'danger' : 'neutral'}>
                          {r.ruleTrack === 'risk_redline' ? '风险提示' : '隐私屏蔽'}
                        </Badge>
                        <span className="truncate font-semibold text-ink-primary">{r.keyword}</span>
                        {r.note && <span className="truncate text-ink-muted">· {r.note}</span>}
                      </div>
                      {isSysAdmin && (
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          aria-label={`删除词条 ${r.keyword}`}
                          onClick={() => handleDeleteRule(r.id, r.keyword)}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-danger-fg" aria-hidden="true" />
                        </Button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>
        )}

        {/* ==================== TAB 3：脱敏效果测试 ==================== */}
        {governanceTab === 'sandbox' && isSysAdmin && (
          <form
            onSubmit={handlePreview}
            className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card"
          >
            <div>
              <h2 className="text-sm font-semibold text-ink-primary">送模脱敏与风险词效果预览</h2>
              <p className="mt-0.5 text-xs text-ink-muted">
                粘贴任意一段简历样例，实时查看送入外部大模型前的隐私隐藏与风险预警效果（不会保存到业务数据）。
              </p>
            </div>

            {errorMsg && (
              <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-3 text-xs text-danger-fg">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{errorMsg}</span>
              </div>
            )}

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="sandbox-redlines" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                  测试风险提示词（保留原文并标记预警）
                </label>
                <input
                  id="sandbox-redlines"
                  type="text"
                  value={redlineRaw}
                  onChange={(e) => setRedlineRaw(e.target.value)}
                  placeholder="例如：竞业限制协议, 简历造假"
                  className="apple-input min-h-[38px] w-full px-3 text-xs"
                />
              </div>
              <div>
                <label htmlFor="sandbox-masks" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                  测试自定义屏蔽词（送模替换为 [已屏蔽]）
                </label>
                <input
                  id="sandbox-masks"
                  type="text"
                  value={customMaskRaw}
                  onChange={(e) => setCustomMaskRaw(e.target.value)}
                  placeholder="例如：内部机密项目代号"
                  className="apple-input min-h-[38px] w-full px-3 text-xs"
                />
              </div>
            </div>

            <div>
              <label htmlFor="sandbox-sample" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                示例简历文本
              </label>
              <textarea
                id="sandbox-sample"
                rows={4}
                value={sampleText}
                onChange={(e) => setSampleText(e.target.value)}
                placeholder="粘贴示例简历正文，如：张三，毕业于浙江大学计算机系，手机号 13812345678，签署过竞业限制协议…"
                className="apple-input w-full p-3 text-xs"
              />
            </div>

            <div className="flex justify-end">
              <Button type="submit" variant="primary" className="rounded-full" loading={isTesting}>
                预览脱敏效果
              </Button>
            </div>

            {result && (
              <div className="space-y-2.5 rounded-card border border-border-subtle bg-canvas/80 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-ink-primary">
                    送模脱敏预览（已自动隐藏 {result.maskedTokensCount} 处隐私信息）
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {result.matchedRedlines.length === 0 ? (
                      <Badge variant="success">未触发风险词</Badge>
                    ) : (
                      result.matchedRedlines.map((word) => (
                        <Badge key={word} variant="danger">
                          命中风险词：{word}
                        </Badge>
                      ))
                    )}
                  </div>
                </div>
                <pre className="wrap-anywhere whitespace-pre-wrap rounded-control border border-border-subtle bg-surface p-3.5 font-mono text-xs text-ink-primary">
                  {formatDisplayText(result.annotatedText)}
                </pre>
              </div>
            )}
          </form>
        )}
      </div>
    </div>
  )
}
