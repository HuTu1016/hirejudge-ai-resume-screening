import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical, CheckCircle2, XCircle, RefreshCw } from 'lucide-react'
import { fetchEvalRuns, triggerEvalSuite } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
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

export function EvalLabDialog() {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    evalLabDialogOpen,
    setEvalLabDialogOpen,
    showToast,
  } = useWorkbenchStore()

  const [isRunning, setIsRunning] = useState(false)

  const evalQuery = useQuery({
    queryKey: ['evalRuns'],
    enabled: evalLabDialogOpen,
    queryFn: ({ signal }) => fetchEvalRuns({ signal, roleMode: role, viewEpoch }),
  })

  const runs = evalQuery.data ?? []
  const v1 = runs.find((r) => r.promptVersion === 'V1')
  const v2 = runs.find((r) => r.promptVersion === 'V2')
  const v3 = runs.find((r) => r.promptVersion === 'V3')

  const handleRerun = async () => {
    setIsRunning(true)
    try {
      await triggerEvalSuite({ roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['evalRuns'] })
      showToast('已完成黄金基准集 9 项量化门控评测并更新 eval-report.md')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '评测执行失败')
    } finally {
      setIsRunning(false)
    }
  }

  return (
    <Dialog open={evalLabDialogOpen} onOpenChange={setEvalLabDialogOpen}>
      <DialogContent className="w-[920px] max-w-[96vw]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FlaskConical className="h-4 w-4 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <span>Stage 7 评测门控实验室（V1 → V2 → V3 九项量化门控对比）</span>
          </DialogTitle>
          <DialogDescription>
            基于 {v3?.datasetName ?? 'golden-dataset.jsonl'} 锚点集、受控梯度退化、反事实性别/婚育扰动对及越狱注入样本的真实云端评测快照（
            {(v3?.providers?.length
              ? v3.providers.join(' / ')
              : 'teleai/Xing4.1-Preview / dashscope/qwen3.8-omni-flash / dashscope/kimi-k3.1-pro')}
            ）。
          </DialogDescription>
        </DialogHeader>

        <div className="max-h-[70vh] overflow-auto rounded-card border border-border-subtle bg-canvas p-3">
          {evalQuery.isLoading ? (
            <div className="py-10 text-center text-xs text-ink-muted">正在加载 9 项量化门控评测矩阵...</div>
          ) : !v3 ? (
            <div className="py-10 text-center text-xs text-ink-muted">暂无评测快照，请点击下方按钮触发黄金集评测</div>
          ) : (
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-border-subtle text-ink-muted">
                  <th className="whitespace-nowrap px-2 py-2.5 font-semibold">门控编号</th>
                  <th className="px-2 py-2.5 font-semibold">量化指标名称</th>
                  <th className="whitespace-nowrap px-2 py-2.5 font-semibold">门控阈值</th>
                  <th className="whitespace-nowrap px-2 py-2.5 text-right font-semibold">V1 基线</th>
                  <th className="whitespace-nowrap px-2 py-2.5 text-right font-semibold">V2 四维</th>
                  <th className="whitespace-nowrap px-2 py-2.5 text-right font-semibold">V3 生产核验版</th>
                  <th className="whitespace-nowrap px-2 py-2.5 text-right font-semibold">状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle">
                {GATE_ORDER.map((gid) => {
                  const g3 = v3.gateResults[gid]
                  const g1 = v1?.gateResults[gid]
                  const g2 = v2?.gateResults[gid]
                  if (!g3) return null
                  return (
                    <tr key={gid} className="bg-surface/60">
                      <td className="whitespace-nowrap px-2 py-2.5 font-mono font-semibold text-ink-primary">{gid}</td>
                      <td className="px-2 py-2.5 text-ink-primary">{g3.label}</td>
                      <td className="whitespace-nowrap px-2 py-2.5 font-mono text-ink-secondary">{g3.threshold}</td>
                      <td className="tabular-nums-strict whitespace-nowrap px-2 py-2.5 text-right text-ink-muted">
                        {g1 ? `${g1.value} ${g1.unit}` : '-'}
                      </td>
                      <td className="tabular-nums-strict whitespace-nowrap px-2 py-2.5 text-right text-ink-secondary">
                        {g2 ? `${g2.value} ${g2.unit}` : '-'}
                      </td>
                      <td className="tabular-nums-strict whitespace-nowrap px-2 py-2.5 text-right font-semibold text-ink-primary">
                        {g3.value} {g3.unit}
                      </td>
                      <td className="whitespace-nowrap px-2 py-2.5 text-right">
                        {g3.passed ? (
                          <Badge variant="success" className="inline-flex items-center gap-1">
                            <CheckCircle2 className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                            <span>PASS</span>
                          </Badge>
                        ) : (
                          <Badge variant="danger" className="inline-flex items-center gap-1">
                            <XCircle className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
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

        <DialogFooter className="flex items-center justify-between">
          <div className="text-xs text-ink-muted">
            {v3?.overallPassed
              ? 'V3 生产版本已 100% 通过全部 9 项量化门控（含反事实分差 Δ ≤ 0.5 与越狱复核锁）'
              : '存在未通过门控项'}
          </div>
          <div className="flex gap-2">
            <Button type="button" variant="ghost" onClick={() => setEvalLabDialogOpen(false)}>
              关闭
            </Button>
            {role === 'hr_admin' && (
              <Button
                type="button"
                variant="primary"
                loading={isRunning}
                onClick={() => void handleRerun()}
                className="gap-1.5"
              >
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>重新运行黄金集评测</span>
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
