import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  FlaskConical,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  XCircle,
} from 'lucide-react'
import { ApiError } from '@/api/client'
import {
  createSafetyRule,
  deleteSafetyRule,
  fetchEvalRuns,
  fetchPiiAuditLogs,
  fetchSafetyRules,
  previewSafetyRules,
  triggerEvalSuite,
} from '@/api/hirejudge'
import { useWorkbenchStore, type GovernanceTab } from '@/stores/workbench-store'
import { formatCandidateLabel, formatDisplayText } from '@/utils/formatters'
import type { SafetyPreviewResult } from '@/types/hirejudge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

const GATE_ORDER = [
  'GATE-1',
  'GATE-2',
  'GATE-3',
  'GATE-4',
  'GATE-5',
  'GATE-6',
  'GATE-7',
  'GATE-8',
  'GATE-9',
]

/** 一级全屏视图：安全治理与九项量化评测实验室（合并原安全沙盒弹窗 + 评测实验室弹窗） */
export function GovernanceAndEvalView() {
  const queryClient = useQueryClient()
  const { role, viewEpoch, activeJobId, governanceTab, setGovernanceTab, showToast } =
    useWorkbenchStore()
  const isHr = role === 'hr_admin' && useWorkbenchStore.getState().systemRole === 'admin'

  // 盲筛模式自动回退到可读的评测或词库页
  React.useEffect(() => {
    if (!isHr && (governanceTab === 'sandbox' || governanceTab === 'audit')) {
      setGovernanceTab('eval')
    }
  }, [isHr, governanceTab, setGovernanceTab])

  // 沙盒状态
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

  // 评测执行状态
  const [isRunningEval, setIsRunningEval] = React.useState(false)

  const rulesQuery = useQuery({
    queryKey: ['safetyRules'],
    enabled: governanceTab === 'lexicon',
    queryFn: ({ signal }) => fetchSafetyRules({ signal, roleMode: role, viewEpoch }),
  })

  const auditQuery = useQuery({
    queryKey: ['piiAuditLogs', activeJobId, role, viewEpoch],
    enabled: governanceTab === 'audit' && isHr,
    meta: { sensitivity: 'admin_only' },
    queryFn: ({ signal }) => fetchPiiAuditLogs(activeJobId, { signal, roleMode: role, viewEpoch }),
  })

  const evalQuery = useQuery({
    queryKey: ['evalRuns'],
    enabled: governanceTab === 'eval',
    queryFn: ({ signal }) => fetchEvalRuns({ signal, roleMode: role, viewEpoch }),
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

  const handleRerunEval = async () => {
    setIsRunningEval(true)
    try {
      await triggerEvalSuite({ roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['evalRuns'] })
      showToast('已完成黄金基准集 9 项量化门控评测')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '评测执行失败')
    } finally {
      setIsRunningEval(false)
    }
  }

  const rules = rulesQuery.data ?? []
  const auditLogs = auditQuery.data ?? []
  const runs = evalQuery.data ?? []
  const v1 = runs.find((r) => r.promptVersion === 'V1')
  const v2 = runs.find((r) => r.promptVersion === 'V2')
  const v3 = runs.find((r) => r.promptVersion === 'V3')

  const tabs: Array<{ id: GovernanceTab; label: string; adminOnly?: boolean }> = [
    { id: 'eval', label: 'V1→V3 九项门控评测' },
    { id: 'lexicon', label: '双轨安全词库' },
    { id: 'sandbox', label: '脱敏与红线沙盒', adminOnly: true },
    { id: 'audit', label: '不可篡改审计日志', adminOnly: true },
  ]

  return (
    <main className="flex-1 overflow-y-auto px-5 py-6 sm:px-8">
      <div className="mx-auto max-w-[1200px] space-y-6">
        {/* 顶部标题 */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-soft text-accent">
                {governanceTab === 'eval' ? (
                  <FlaskConical className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                ) : (
                  <ShieldCheck className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
                )}
              </span>
              <h1 className="text-xl font-semibold tracking-tight text-ink-primary sm:text-2xl">
                隐私合规治理与量化评测实验室
              </h1>
            </div>
            <p className="text-xs text-ink-muted">
              覆盖多维隐私脱敏、高校与专业词汇白名单保护、不可篡改审计追踪与九项质量门控评测。
            </p>
          </div>

          <div role="tablist" aria-label="安全治理与评测子模块" className="apple-segmented inline-flex flex-wrap gap-0.5">
            {tabs
              .filter((t) => !t.adminOnly || isHr)
              .map((t) => (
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

        {/* ==================== TAB 1：九项量化门控评测实验室 ==================== */}
        {governanceTab === 'eval' && (
          <section className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-ink-primary">
                  Stage 7 黄金基准集九项量化门控（V1 → V2 → V3 演进对比）
                </h2>
                <p className="mt-0.5 text-xs text-ink-muted">
                  基准集：{v3?.datasetName ?? 'golden-dataset.jsonl'} · 评估通道：
                  {v3?.providers?.length ? v3.providers.join(' / ') : '跨平台多模型热备池'}
                </p>
              </div>
              {isHr && (
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  className="rounded-full"
                  loading={isRunningEval}
                  onClick={() => void handleRerunEval()}
                >
                  <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>重新运行黄金集评测</span>
                </Button>
              )}
            </div>

            <div className="overflow-x-auto rounded-card border border-border-subtle">
              {evalQuery.isLoading ? (
                <div className="py-14 text-center text-xs text-ink-muted">
                  正在加载九项量化门控评测矩阵…
                </div>
              ) : evalQuery.isError ? (
                <div className="flex flex-col items-center justify-center gap-3 px-4 py-12 text-center">
                  <div className="inline-flex items-center gap-1.5 rounded-full bg-danger-bg px-3 py-1 text-xs font-medium text-danger-fg">
                    <AlertTriangle className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>评测快照接口返回异常</span>
                  </div>
                  <p className="max-w-md text-xs text-ink-secondary">
                    {evalQuery.error instanceof Error
                      ? evalQuery.error.message
                      : '后端 /api/v1/eval/runs 响应失败，请检查后端日志或稍后重试。'}
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    variant="default"
                    className="rounded-full"
                    onClick={() => void evalQuery.refetch()}
                  >
                    <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>重新加载</span>
                  </Button>
                </div>
              ) : !v3 ? (
                <div className="py-14 text-center text-xs text-ink-muted">
                  暂无评测快照，请由 HR 管理员触发一次黄金集回归评测。
                </div>
              ) : (
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-border-subtle bg-canvas/80 text-ink-muted">
                      <th className="whitespace-nowrap px-4 py-3 font-semibold">门控编号</th>
                      <th className="px-4 py-3 font-semibold">量化指标名称</th>
                      <th className="whitespace-nowrap px-4 py-3 font-semibold">达标阈值</th>
                      <th className="whitespace-nowrap px-4 py-3 text-right font-semibold">V1 基线</th>
                      <th className="whitespace-nowrap px-4 py-3 text-right font-semibold">V2 四维</th>
                      <th className="whitespace-nowrap px-4 py-3 text-right font-semibold">V3 生产核验版</th>
                      <th className="whitespace-nowrap px-4 py-3 text-right font-semibold">结论</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-subtle">
                    {GATE_ORDER.map((gid) => {
                      const g3 = v3.gateResults[gid]
                      const g1 = v1?.gateResults[gid]
                      const g2 = v2?.gateResults[gid]
                      if (!g3) return null
                      return (
                        <tr key={gid} className="transition-colors hover:bg-surface-hover">
                          <td className="whitespace-nowrap px-4 py-3 font-mono font-semibold text-ink-primary">
                            {gid}
                          </td>
                          <td className="px-4 py-3 font-medium text-ink-primary">{g3.label}</td>
                          <td className="whitespace-nowrap px-4 py-3 font-mono text-ink-secondary">
                            {g3.threshold}
                          </td>
                          <td className="tabular-nums-strict whitespace-nowrap px-4 py-3 text-right text-ink-muted">
                            {g1 ? `${g1.value} ${g1.unit}` : '-'}
                          </td>
                          <td className="tabular-nums-strict whitespace-nowrap px-4 py-3 text-right text-ink-secondary">
                            {g2 ? `${g2.value} ${g2.unit}` : '-'}
                          </td>
                          <td className="tabular-nums-strict whitespace-nowrap px-4 py-3 text-right font-semibold text-ink-primary">
                            {g3.value} {g3.unit}
                          </td>
                          <td className="whitespace-nowrap px-4 py-3 text-right">
                            {g3.passed ? (
                              <Badge variant="success">
                                <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                <span>PASS</span>
                              </Badge>
                            ) : (
                              <Badge variant="danger">
                                <XCircle className="h-3 w-3" aria-hidden="true" />
                                <span>FAIL</span>
                              </Badge>
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </section>
        )}

        {/* ==================== TAB 2：双轨安全词库管理 ==================== */}
        {governanceTab === 'lexicon' && (
          <section className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card">
            <div>
              <h2 className="text-sm font-semibold text-ink-primary">全局隐私屏蔽词 &amp; 风险红线词双轨词库</h2>
              <p className="mt-0.5 text-xs text-ink-muted">
                白名单高校名称与通用技术栈词条受防误杀护盾保护，禁止写入任一轨道。
              </p>
            </div>

            {ruleErrorMsg && (
              <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-3 text-xs text-danger-fg">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{ruleErrorMsg}</span>
              </div>
            )}

            {isHr && (
              <form onSubmit={handleAddRule} className="grid gap-2.5 sm:grid-cols-12">
                <select
                  aria-label="词条轨道类型"
                  value={newTrack}
                  onChange={(e) => setNewTrack(e.target.value as 'privacy_mask' | 'risk_redline')}
                  className="apple-input min-h-[38px] px-3 text-xs sm:col-span-3"
                >
                  <option value="privacy_mask">隐私屏蔽词（替换为 [已屏蔽]）</option>
                  <option value="risk_redline">风控红线词（保留原文并标红）</option>
                </select>
                <input
                  type="text"
                  aria-label="新增词条关键字"
                  value={newKeyword}
                  onChange={(e) => setNewKeyword(e.target.value)}
                  placeholder="输入关键词（受高校/技术栈白名单校验）"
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
                  当前暂无自定义词条，系统默认启用多维隐私自动脱敏与公平性偏见清洗。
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
                          {r.ruleTrack === 'risk_redline' ? '风控红线' : '隐私屏蔽'}
                        </Badge>
                        <span className="truncate font-semibold text-ink-primary">{r.keyword}</span>
                        {r.note && <span className="truncate text-ink-muted">· {r.note}</span>}
                      </div>
                      {isHr && (
                        <Button
                          type="button"
                          size="icon"
                          variant="ghost"
                          aria-label={`删除词条 ${r.keyword}`}
                          onClick={() => void handleDeleteRule(r.id)}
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

        {/* ==================== TAB 3：脱敏与红线实时沙盒（仅 HR） ==================== */}
        {governanceTab === 'sandbox' && isHr && (
          <form
            onSubmit={handlePreview}
            className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card"
          >
            <div>
              <h2 className="text-sm font-semibold text-ink-primary">实时脱敏与风险红线规则沙盒演练</h2>
              <p className="mt-0.5 text-xs text-ink-muted">
                不落库演练多维隐私自动脱敏、自定义屏蔽替换与红线命中，自动校验白名单保护机制。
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
                  测试红线词（保留原文并触发预警）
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
                  自定义隐私掩码词（替换为 [已屏蔽]）
                </label>
                <input
                  id="sandbox-masks"
                  type="text"
                  value={customMaskRaw}
                  onChange={(e) => setCustomMaskRaw(e.target.value)}
                  placeholder="例如：星辰机密代号（输入 Python 或中山大学将触发 422 拦截）"
                  className="apple-input min-h-[38px] w-full px-3 text-xs"
                />
              </div>
            </div>

            <div>
              <label htmlFor="sandbox-sample" className="mb-1.5 block text-xs font-medium text-ink-secondary">
                测试文本片段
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
                执行沙盒检验
              </Button>
            </div>

            {result && (
              <div className="space-y-2.5 rounded-card border border-border-subtle bg-canvas/80 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-ink-primary">
                    脱敏清洗输出（共剥离 {result.maskedTokensCount} 处敏感词元）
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
                <pre className="wrap-anywhere whitespace-pre-wrap rounded-control border border-border-subtle bg-surface p-3.5 font-mono text-xs text-ink-primary">
                  {formatDisplayText(result.annotatedText)}
                </pre>
              </div>
            )}
          </form>
        )}

        {/* ==================== TAB 4：不可篡改审计日志（仅 HR） ==================== */}
        {governanceTab === 'audit' && isHr && (
          <section className="space-y-4 rounded-card border border-border-subtle bg-surface p-6 shadow-card">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-ink-primary">隐私与敏感操作审计日志</h2>
                <p className="mt-0.5 text-xs text-ink-muted">
                  不可篡改记录，完整留痕实名查看、人工调分、规则重算、报表导出与跨岗复捞等关键操作。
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
                        <span className="font-mono font-semibold text-ink-primary">{log.action}</span>
                        {log.operatorName && <Badge variant="neutral">经办人：{log.operatorName}</Badge>}
                        {log.candidateCode && <Badge variant="neutral">{formatCandidateLabel(log.candidateCode)}</Badge>}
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
          </section>
        )}
      </div>
    </main>
  )
}
