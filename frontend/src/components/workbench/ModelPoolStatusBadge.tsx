import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Cpu, Database, RefreshCw, RotateCcw, ShieldAlert } from 'lucide-react'
import { fetchSystemHealth, resetQuotaCache } from '@/api/hirejudge'
import { useWorkbenchStore } from '@/stores/workbench-store'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

function formatShortModel(slotId: string | null | undefined): string {
  if (!slotId) return '未配置'
  const parts = slotId.split('/')
  return parts.length > 1 ? parts.slice(1).join('/') : slotId
}

function formatProviderLabel(slotId: string): string {
  if (slotId.startsWith('teleai/')) return '天翼AI'
  if (slotId.startsWith('dashscope/')) return '阿里云百炼'
  return '云端模型'
}

/** 工作台顶部：跨平台免费大模型池热备状态 + 本地 BGE-512 语义向量实时监控胶囊 */
export function ModelPoolStatusBadge() {
  const queryClient = useQueryClient()
  const { role, viewEpoch, showToast } = useWorkbenchStore()
  const [open, setOpen] = React.useState(false)
  const [isResetting, setIsResetting] = React.useState(false)

  const healthQuery = useQuery({
    queryKey: ['systemHealth'],
    queryFn: ({ signal }) => fetchSystemHealth({ signal, roleMode: role, viewEpoch }),
    refetchInterval: 30000,
    staleTime: 10000,
  })

  const health = healthQuery.data
  const llm = health?.llm
  const totalSlots = llm?.freeModelPool?.length ?? 0
  const availableCount = llm?.availableFreeModels?.length ?? 0
  const exhaustedSet = new Set(llm?.exhaustedFreeModels ?? [])
  const allExhausted = Boolean(llm?.allFreeQuotaExhausted)
  const activeSlot = llm?.activeModel || llm?.primaryModel || null

  const dotClass = !health
    ? 'bg-ink-muted'
    : allExhausted
      ? 'bg-danger-fg'
      : exhaustedSet.size > 0
        ? 'bg-warning-fg'
        : 'bg-success-fg'

  const handleResetQuota = async () => {
    setIsResetting(true)
    try {
      await resetQuotaCache({ roleMode: role, viewEpoch })
      await queryClient.invalidateQueries({ queryKey: ['systemHealth'] })
      showToast('已清空免费模型额度熔断缓存，恢复天翼 AI 优先热备顺序')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '重置熔断缓存失败')
    } finally {
      setIsResetting(false)
    }
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid="model-pool-status-trigger"
          aria-label="查看跨平台免费大模型热备池与向量引擎状态"
          className={cn(
            'inline-flex h-[34px] items-center gap-2 rounded-control border px-2.5 text-xs font-medium transition-colors',
            allExhausted
              ? 'border-danger-border bg-danger-bg text-danger-fg'
              : 'border-border-control bg-surface text-ink-primary hover:bg-surface-hover'
          )}
        >
          <span className={cn('h-2 w-2 shrink-0 rounded-full', dotClass)} aria-hidden="true" />
          <Cpu className="h-3.5 w-3.5 shrink-0 text-ink-secondary" strokeWidth={1.75} aria-hidden="true" />
          <span className="max-w-[140px] truncate font-mono text-[11px]">
            {allExhausted ? '额度不够' : formatShortModel(activeSlot)}
          </span>
          {totalSlots > 0 && (
            <span className="tabular-nums-strict rounded bg-elevated-muted px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary">
              {availableCount}/{totalSlots}
            </span>
          )}
        </button>
      </PopoverTrigger>

      <PopoverContent align="end" className="w-[360px] p-3.5">
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2 border-b border-border-subtle pb-2">
            <div>
              <div className="text-xs font-bold text-ink-primary">跨平台免费大模型热备池</div>
              <div className="text-[11px] text-ink-muted">
                天翼 AI 优先 · 用完自动无缝切阿里云到期日优先池
              </div>
            </div>
            <button
              type="button"
              onClick={() => void healthQuery.refetch()}
              aria-label="刷新模型池健康状态"
              className="inline-flex h-7 w-7 items-center justify-center rounded-control border border-border-subtle text-ink-secondary hover:bg-surface-hover hover:text-ink-primary"
            >
              <RefreshCw
                className={cn('h-3.5 w-3.5', healthQuery.isFetching && 'animate-spin')}
                strokeWidth={1.75}
                aria-hidden="true"
              />
            </button>
          </div>

          {allExhausted && (
            <div className="flex items-start gap-2 rounded-control border border-danger-border bg-danger-bg p-2 text-xs text-danger-fg">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              <span>所有跨平台免费模型额度均已耗尽（HTTP 402 熔断保护已生效）。</span>
            </div>
          )}

          {/* 有序免费模型槽位列表 */}
          <div className="space-y-1.5">
            {(llm?.freeModelPool ?? []).map((slotId, index) => {
              const isExhausted = exhaustedSet.has(slotId)
              const isActive = !isExhausted && activeSlot === slotId
              return (
                <div
                  key={slotId}
                  className="flex items-center justify-between gap-2 rounded-control border border-border-subtle bg-canvas px-2.5 py-1.5 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="tabular-nums-strict font-mono text-[10px] text-ink-muted">
                      P{index + 1}
                    </span>
                    <span className="shrink-0 rounded bg-elevated-muted px-1.5 py-0.5 text-[10px] text-ink-secondary">
                      {formatProviderLabel(slotId)}
                    </span>
                    <span className="truncate font-mono text-[11px] text-ink-primary">
                      {formatShortModel(slotId)}
                    </span>
                  </div>
                  {isExhausted ? (
                    <Badge variant="danger">已耗尽</Badge>
                  ) : isActive ? (
                    <Badge variant="success">当前主用</Badge>
                  ) : (
                    <Badge variant="neutral">热备待命</Badge>
                  )}
                </div>
              )
            })}
          </div>

          {/* 底层向量与基础设施实时状态 */}
          <div className="space-y-1.5 border-t border-border-subtle pt-2.5 text-[11px]">
            <div className="flex items-center justify-between text-ink-secondary">
              <span className="inline-flex items-center gap-1.5">
                <Database className="h-3.5 w-3.5 text-ink-muted" strokeWidth={1.75} aria-hidden="true" />
                <span>语义向量引擎</span>
              </span>
              <span className="font-mono text-ink-primary">
                {health?.embedding
                  ? `${health.embedding.model} (${health.embedding.dimensions}d${health.embedding.vectorDegraded ? ' · 降级' : ' · ONNX'})`
                  : '检测中'}
              </span>
            </div>
            <div className="flex items-center justify-between text-ink-secondary">
              <span>PostgreSQL pgvector / Redis</span>
              <span className="font-mono text-ink-primary">
                {health?.postgres?.connected ? 'PG 正常' : 'PG 异常'} ·{' '}
                {health?.redis?.connected ? 'Redis 正常' : 'Redis 异常'}
              </span>
            </div>
            {health?.queue && (
              <div className="flex items-center justify-between text-ink-secondary">
                <span>持久化任务队列 / 认证底座</span>
                <span className="font-mono text-ink-primary">
                  {health.queue.workersAlive} Workers · JWT HS256
                </span>
              </div>
            )}
          </div>

          {role === 'hr_admin' && (
            <div className="flex justify-end border-t border-border-subtle pt-2">
              <Button
                type="button"
                variant="default"
                size="sm"
                loading={isResetting}
                onClick={() => void handleResetQuota()}
                className="gap-1.5"
              >
                <RotateCcw className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                <span>重置额度熔断缓存</span>
              </Button>
            </div>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}
