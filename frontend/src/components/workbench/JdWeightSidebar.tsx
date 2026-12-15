import { useEffect, useState } from 'react'
import { AlertTriangle, Flag, Lock, Plus, SlidersHorizontal, Unlock, X } from 'lucide-react'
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
  embedded?: boolean
  jobs: JobProfile[]
  activeJob: JobProfile | null
  hasAnyOverrides: boolean
  isRecalculating: boolean
  onSelectJob: (jobId: string) => void
  onRecalculate: (weights: DimensionWeights, preserveOverrides: boolean) => Promise<void>
}

/** Apple macOS 毛玻璃侧栏：岗位切换、JD 核心能力胶囊、四维权重滑块与硬门槛红线 */
export function JdWeightSidebar({
  embedded = false,
  jobs,
  activeJob,
  hasAnyOverrides,
  isRecalculating,
  onSelectJob,
  onRecalculate,
}: JdWeightSidebarProps) {
  const {
    role,
    sidebarCollapsed,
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
      {!embedded && jdDrawerMobileOpen && (
        <div
          className="fixed inset-0 z-30 backdrop-blur-[4px] xl:hidden"
          style={{ backgroundColor: 'var(--overlay-scrim)' }}
          onClick={() => setJdDrawerMobileOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="岗位 JD 语义与权重联动侧栏"
        className={embedded ? 'flex w-full flex-col gap-4' : cn(
          'glass-chrome flex w-[284px] shrink-0 flex-col gap-4 overflow-y-auto overscroll-contain border-r p-4 transition-all duration-200',
          sidebarCollapsed ? 'xl:hidden' : 'xl:flex',
          'max-xl:hidden',
          jdDrawerMobileOpen &&
            'max-xl:fixed max-xl:bottom-0 max-xl:left-0 max-xl:top-[54px] max-xl:z-40 max-xl:flex max-xl:shadow-floating'
        )}
      >
        {/* 岗位选择器 */}
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="job-selector" className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
              当前筛选岗位
            </label>
            <div className="flex items-center gap-1">
              {isHr && (
                <button
                  type="button"
                  data-testid="new-job-trigger"
                  onClick={() => setJobCreateDialogOpen(true)}
                  className="inline-flex items-center gap-1 rounded-full bg-accent-soft px-2.5 py-0.5 text-[11px] font-semibold text-accent transition-colors hover:bg-accent hover:text-ink-on-accent"
                >
                  <Plus className="h-3 w-3" strokeWidth={2} aria-hidden="true" />
                  <span>新建</span>
                </button>
              )}
              {!embedded && jdDrawerMobileOpen && (
                <button
                  type="button"
                  onClick={() => setJdDrawerMobileOpen(false)}
                  aria-label="收起岗位规则侧栏"
                  className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-secondary hover:bg-elevated-muted xl:hidden"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              )}
            </div>
          </div>

          <select
            id="job-selector"
            name="activeJob"
            value={activeJob?.id ?? ''}
            disabled={jobs.length === 0}
            onChange={(e) => onSelectJob(e.target.value)}
            className="apple-input min-h-[38px] w-full px-3 text-[13px] font-semibold disabled:opacity-60"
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

          <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
            <Badge variant={isHr ? 'admin' : 'blind'}>
              {isHr ? <Unlock className="h-3 w-3" aria-hidden="true" /> : <Lock className="h-3 w-3" aria-hidden="true" />}
              <span>{isHr ? '规则可编辑' : '盲筛只读'}</span>
            </Badge>
            {activeJob?.vectorDegraded && (
              <Badge variant="warning">
                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                <span>关键词匹配模式</span>
              </Badge>
            )}
          </div>
        </div>

        {/* JD 核心能力胶囊 */}
        <section className="rounded-card border border-border-subtle bg-surface/85 p-3.5 shadow-card">
          <div className="mb-2.5 text-xs font-semibold text-ink-primary">JD 核心能力胶囊</div>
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
        </section>

        {/* 四维动态权重 */}
        <section className="rounded-card border border-border-subtle bg-surface/85 p-3.5 shadow-card">
          <div className="mb-3 flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-primary">
              <SlidersHorizontal className="h-3.5 w-3.5 text-accent" strokeWidth={1.85} aria-hidden="true" />
              <span>四维动态权重</span>
            </span>
            <span
              className={cn(
                'tabular-nums-strict rounded-full px-2 py-0.5 text-[11px] font-semibold',
                weightsValid
                  ? 'bg-success-bg text-success-fg'
                  : 'bg-danger-bg text-danger-fg'
              )}
            >
              合计 {sum}%
            </span>
          </div>

          <div className="space-y-3">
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
              className="mt-3 flex items-center gap-1.5 rounded-control border border-danger-border bg-danger-bg px-2.5 py-1.5 text-[11px] text-danger-fg"
            >
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>四维合计必须为 100% 且最多 1 项为 0%</span>
            </div>
          )}

          {isHr && (
            <div className="mt-3.5 flex gap-2">
              <Button size="sm" variant="default" className="flex-1" onClick={normalizeWeights}>
                自动归一化
              </Button>
              <Button
                variant="primary"
                size="sm"
                className="flex-1"
                disabled={!weightsValid || !activeJob}
                loading={isRecalculating}
                onClick={handleRecalcClick}
              >
                应用重算
              </Button>
            </div>
          )}
        </section>

        {/* 硬门槛与红线词 */}
        <section className="rounded-card border border-border-subtle bg-surface/85 p-3.5 shadow-card">
          <div className="mb-1.5 text-xs font-semibold text-ink-primary">一票否决硬门槛 &amp; 红线</div>
          <p className="text-xs leading-relaxed text-ink-secondary">
            {activeJob?.hardGatesSummary || '当前岗位未启用硬门槛封顶'}
          </p>
          {activeJob && activeJob.redlineKeywords.length > 0 && (
            <div className="mt-2.5 flex items-start gap-1.5 rounded-control bg-danger-bg/65 px-2.5 py-2 text-[11px] text-danger-fg">
              <Flag className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="wrap-anywhere">风险词：{activeJob.redlineKeywords.join(' · ')}</span>
            </div>
          )}
        </section>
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
            <Button size="sm" variant="ghost" onClick={() => setConfirmOpen(false)}>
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
