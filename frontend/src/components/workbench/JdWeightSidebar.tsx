import { useEffect, useState } from 'react'
import { AlertTriangle, Flag, Lock, Plus, Unlock, X } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { WeightSlider } from '@/components/ui/slider'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import type { DimensionWeights, JobProfile } from '@/types/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { cn } from '@/lib/utils'

interface JdWeightSidebarProps {
  jobs: JobProfile[]
  activeJob: JobProfile | null
  hasAnyOverrides: boolean
  isRecalculating: boolean
  onSelectJob: (jobId: string) => void
  onRecalculate: (weights: DimensionWeights, preserveOverrides: boolean) => Promise<void>
}

/** 左二栏 280px 岗位 JD 语义树与四维权重联动台（EXPERIENCE.md §2.1 & §6.2） */
export function JdWeightSidebar({
  jobs,
  activeJob,
  hasAnyOverrides,
  isRecalculating,
  onSelectJob,
  onRecalculate,
}: JdWeightSidebarProps) {
  const {
    role,
    jdDrawerMobileOpen,
    setJdDrawerMobileOpen,
    setJobCreateDialogOpen,
    showToast,
  } = useWorkbenchStore()
  const isHr = role === 'hr_admin'

  const [weights, setWeights] = useState<DimensionWeights>(
    activeJob?.weights ?? { skill: 45, project: 25, experience: 15, education: 15 }
  )
  const [confirmOpen, setConfirmOpen] = useState(false)

  useEffect(() => {
    if (activeJob) {
      setWeights(activeJob.weights)
    }
  }, [activeJob])

  const sum = weights.skill + weights.project + weights.experience + weights.education
  const zeroCount = [weights.skill, weights.project, weights.experience, weights.education].filter(
    (v) => v === 0
  ).length
  const weightsValid = sum === 100 && zeroCount <= 1

  function normalizeWeights() {
    if (sum === 0) {
      setWeights({ skill: 45, project: 25, experience: 15, education: 15 })
      showToast('总和为 0，已重置为标准 45 / 25 / 15 / 15 权重')
      return
    }
    const keys: Array<keyof DimensionWeights> = ['skill', 'project', 'experience', 'education']
    const raw = keys.map((k) => Math.round((weights[k] / sum) * 100))
    const diff = 100 - raw.reduce((a, b) => a + b, 0)
    const maxIdx = raw.indexOf(Math.max(...raw))
    raw[maxIdx] += diff
    setWeights({
      skill: raw[0],
      project: raw[1],
      experience: raw[2],
      education: raw[3],
    })
    showToast('已自动归一化权重至 100%')
  }

  async function handleRecalcClick() {
    if (!weightsValid) return
    if (hasAnyOverrides) {
      setConfirmOpen(true)
      return
    }
    await onRecalculate(weights, true)
  }

  return (
    <>
      <aside
        aria-label="岗位 JD 语义与权重联动台"
        className={cn(
          'z-15 flex w-[280px] shrink-0 flex-col gap-3.5 overflow-y-auto overscroll-contain border-r border-border-subtle bg-surface p-4',
          'max-[1279px]:hidden',
          jdDrawerMobileOpen &&
            'max-[1279px]:fixed max-[1279px]:bottom-0 max-[1279px]:left-12 max-[1279px]:top-0 max-[1279px]:z-30 max-[1279px]:flex max-[1279px]:shadow-floating max-[420px]:left-10'
        )}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex items-center justify-between">
              <label htmlFor="job-selector" className="block text-xs text-ink-muted">
                当前筛选岗位
              </label>
              {isHr && (
                <button
                  type="button"
                  onClick={() => setJobCreateDialogOpen(true)}
                  className="inline-flex items-center gap-0.5 rounded-control px-1.5 py-0.5 text-xs font-semibold text-accent transition-colors hover:bg-accent-soft"
                >
                  <Plus className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                  <span>新建岗位</span>
                </button>
              )}
            </div>
            <select
              id="job-selector"
              name="activeJob"
              value={activeJob?.id ?? ''}
              disabled={jobs.length === 0}
              onChange={(e) => onSelectJob(e.target.value)}
              className="w-full rounded-control border border-border-control bg-surface px-2.5 py-1.5 text-[13px] font-semibold text-ink-primary disabled:opacity-60"
            >
              {jobs.length === 0 ? (
                <option value="">暂未加载岗位配置</option>
              ) : (
                jobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.title}
                  </option>
                ))
              )}
            </select>
          </div>

          {jdDrawerMobileOpen && (
            <Button
              size="icon"
              variant="ghost"
              className="lg:hidden"
              aria-label="收起权重台"
              onClick={() => setJdDrawerMobileOpen(false)}
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
        </div>

        <div className="flex items-center justify-between">
          <Badge variant={isHr ? 'admin' : 'blind'}>
            {isHr ? <Unlock className="h-3 w-3" aria-hidden="true" /> : <Lock className="h-3 w-3" aria-hidden="true" />}
            <span>{isHr ? '规则可编辑' : '盲筛只读'}</span>
          </Badge>
          {activeJob?.vectorDegraded && (
            <Badge variant="warning">
              <AlertTriangle className="h-3 w-3" aria-hidden="true" />
              <span>词法降级</span>
            </Badge>
          )}
        </div>

        <div className="rounded-card border border-border-subtle bg-canvas p-3">
          <div className="mb-2 text-[13px] font-semibold text-ink-primary">JD 提炼能力胶囊</div>
          <div className="flex flex-wrap gap-1.5">
            {activeJob && activeJob.capabilities.length > 0 ? (
              activeJob.capabilities.map((cap) => (
                <Badge key={cap} variant="neutral" translate="no">
                  {cap}
                </Badge>
              ))
            ) : (
              <span className="text-xs text-ink-muted">连接岗位配置后自动展示核心能力标签</span>
            )}
          </div>
        </div>

        <div className="rounded-card border border-border-subtle bg-canvas p-3">
          <div className="mb-2.5 flex items-center justify-between">
            <span className="text-[13px] font-semibold text-ink-primary">四维动态权重</span>
            <span
              className={cn(
                'tabular-nums-strict text-xs font-semibold',
                weightsValid ? 'text-success-fg' : 'text-danger-fg'
              )}
            >
              {sum}%
            </span>
          </div>

          <div className="space-y-2.5">
            <WeightSlider
              id="w-skill"
              label="专业能力"
              value={weights.skill}
              disabled={!isHr}
              state={!isHr ? 'readonly' : weightsValid ? 'valid' : 'invalid'}
              onChange={(v) => setWeights((prev) => ({ ...prev, skill: v }))}
            />
            <WeightSlider
              id="w-project"
              label="项目与业绩"
              value={weights.project}
              disabled={!isHr}
              state={!isHr ? 'readonly' : weightsValid ? 'valid' : 'invalid'}
              onChange={(v) => setWeights((prev) => ({ ...prev, project: v }))}
            />
            <WeightSlider
              id="w-experience"
              label="工作经验"
              value={weights.experience}
              disabled={!isHr}
              state={!isHr ? 'readonly' : weightsValid ? 'valid' : 'invalid'}
              onChange={(v) => setWeights((prev) => ({ ...prev, experience: v }))}
            />
            <WeightSlider
              id="w-education"
              label="教育背景"
              value={weights.education}
              disabled={!isHr}
              state={!isHr ? 'readonly' : weightsValid ? 'valid' : 'invalid'}
              onChange={(v) => setWeights((prev) => ({ ...prev, education: v }))}
            />
          </div>

          {!weightsValid && (
            <div
              role="alert"
              className="mt-2.5 flex items-center gap-1.5 rounded-control border border-danger-border bg-danger-bg px-2.5 py-1.5 text-xs text-danger-fg"
            >
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>四维合计必须为 100% 且最多 1 项为 0%</span>
            </div>
          )}

          {isHr && (
            <div className="mt-3 flex gap-2">
              <Button size="sm" className="flex-1" onClick={normalizeWeights}>
                一键归一化
              </Button>
              <Button
                variant="primary"
                size="sm"
                className="flex-1"
                disabled={!weightsValid || !activeJob}
                loading={isRecalculating}
                onClick={handleRecalcClick}
              >
                重算排名
              </Button>
            </div>
          )}
        </div>

        <div className="rounded-card border border-border-subtle bg-canvas p-3">
          <div className="mb-1.5 text-[13px] font-semibold text-ink-primary">硬门槛 &amp; 红线词</div>
          <div className="text-[13px] text-ink-secondary">
            {activeJob?.hardGatesSummary ?? '等待读取岗位硬门槛条件'}
          </div>
          {activeJob && activeJob.redlineKeywords.length > 0 && (
            <div className="mt-2 flex items-start gap-1.5 text-xs text-danger-fg">
              <Flag className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="wrap-anywhere">预警词：{activeJob.redlineKeywords.join(' / ')}</span>
            </div>
          )}
        </div>
      </aside>

      <Dialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>检测到存在已人工校准候选人</DialogTitle>
            <DialogDescription>
              重算排名时如何处理已有的人工终审分？（默认保留已有人工终审分并标记「规则变更待复核」）
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button size="sm" onClick={() => setConfirmOpen(false)}>
              取消
            </Button>
            <Button
              size="sm"
              onClick={async () => {
                setConfirmOpen(false)
                await onRecalculate(weights, false)
              }}
            >
              清空人工分重算
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={async () => {
                setConfirmOpen(false)
                await onRecalculate(weights, true)
              }}
            >
              保留人工分并重算
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
