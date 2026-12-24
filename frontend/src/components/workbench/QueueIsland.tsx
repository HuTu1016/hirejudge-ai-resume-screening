import * as React from 'react'
import { useQueries, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  Layers,
  Loader2,
  RefreshCw,
  Trash2,
  X,
  XCircle,
} from 'lucide-react'
import { ApiError } from '@/api/client'
import { useWorkbenchStore } from '@/stores/workbench-store'
import {
  fetchBatchStatus,
  resolveBatchConflict,
  retryBatchItem,
} from '@/api/hirejudge'
import type { BatchMicroStage, BatchQueueItem } from '@/types/hirejudge'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'

const STAGE_LABEL: Record<BatchMicroStage, string> = {
  uploading: '正在校验与上传',
  ocr_parsing: '正文与结构化解析',
  pii_masking: '敏感隐私脱敏保护',
  scoring: '多维度模型打分中',
  completed: '已完成入库',
  person_conflict: '检测到同人历史记录冲突',
  prompt_injection_locked: '注入告警已拦截隔离',
  timeout_failed: '解析或模型调用超时失败',
}

function isTerminalStage(stage: BatchMicroStage): boolean {
  return (
    stage === 'completed' ||
    stage === 'prompt_injection_locked' ||
    stage === 'timeout_failed'
  )
}

interface QueueIslandProps {
  embedded?: boolean
  onBatchUpdated: () => void
  onActiveCountChange: (count: number) => void
}

/** Apple 灵动毛玻璃队列浮层（类似 macOS 下载/活动面板，不遮挡整块工作画布） */
export function QueueIsland({
  embedded = false,
  onBatchUpdated,
  onActiveCountChange,
}: QueueIslandProps) {
  const queryClient = useQueryClient()
  const {
    role,
    viewEpoch,
    islandOpen,
    activeBatchIds,
    toggleIsland,
    removeBatchId,
    showToast,
  } = useWorkbenchStore()

  const [busyItemId, setBusyItemId] = React.useState<string | null>(null)
  const completedNotifyRef = React.useRef<Set<string>>(new Set())

  const batchQueries = useQueries({
    queries: activeBatchIds.map((batchId) => ({
      queryKey: ['batch-status', batchId, role, viewEpoch],
      meta: { sensitivity: role === 'hr_admin' ? 'admin_only' : 'blind' },
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        fetchBatchStatus(batchId, { signal, roleMode: role, viewEpoch }),
      refetchInterval: (query: {
        state: { data?: { items: BatchQueueItem[] }; error?: unknown }
      }) => {
        if (query.state.error) return false
        const items = query.state.data?.items
        if (!items || items.length === 0) return 2500
        const hasPending = items.some((item) => !isTerminalStage(item.stage))
        return hasPending ? 2500 : false
      },
      retry: (failureCount: number, error: unknown) => {
        if (error instanceof ApiError && error.status === 404) return false
        return failureCount < 1
      },
    })),
  })

  React.useEffect(() => {
    let activeCount = 0
    batchQueries.forEach((q, idx) => {
      if (q.error instanceof ApiError && q.error.status === 404) {
        const staleId = activeBatchIds[idx]
        if (staleId) removeBatchId(staleId)
        return
      }
      const items = q.data?.items ?? []
      activeCount += items.filter((item) => !isTerminalStage(item.stage)).length
      if (
        q.data &&
        items.length > 0 &&
        items.every((item) => isTerminalStage(item.stage)) &&
        !completedNotifyRef.current.has(q.data.batchId)
      ) {
        completedNotifyRef.current.add(q.data.batchId)
        onBatchUpdated()
      }
    })
    onActiveCountChange(activeCount)
  }, [batchQueries, activeBatchIds, removeBatchId, onActiveCountChange, onBatchUpdated])

  if (!islandOpen && !embedded) return null

  const handleResolveConflict = async (
    batchId: string,
    itemId: string,
    decision: 'overwrite_reassess' | 'keep_existing_skip'
  ) => {
    if (role !== 'hr_admin') {
      showToast('冲突裁决仅限 HR 管理员操作')
      return
    }
    setBusyItemId(itemId)
    try {
      await resolveBatchConflict(batchId, itemId, decision, {
        roleMode: role,
        viewEpoch,
      })
      void queryClient.invalidateQueries({ queryKey: ['batch-status', batchId] })
      showToast(
        decision === 'overwrite_reassess' ? '已选择覆盖并重新评估' : '已保留既有候选人记录'
      )
      onBatchUpdated()
    } catch (err) {
      showToast(err instanceof Error ? err.message : '冲突裁决失败')
    } finally {
      setBusyItemId(null)
    }
  }

  const handleRetryItem = async (batchId: string, itemId: string) => {
    if (role !== 'hr_admin') {
      showToast('仅 HR 管理员可重试失败简历')
      return
    }
    setBusyItemId(itemId)
    try {
      await retryBatchItem(batchId, itemId, { roleMode: role, viewEpoch })
      completedNotifyRef.current.delete(batchId)
      void queryClient.invalidateQueries({ queryKey: ['batch-status', batchId] })
      showToast('已重新提交该简历进入解析队列')
    } catch (err) {
      showToast(err instanceof Error ? err.message : '重试请求失败')
    } finally {
      setBusyItemId(null)
    }
  }

  return (
    <>
      {!embedded && <div
        className="fixed inset-0 z-40"
        onClick={() => toggleIsland(false)}
        aria-hidden="true"
      />}
      <aside
        role="dialog"
        aria-modal="false"
        aria-label="实时筛选队列与冲突裁决中心"
        className={embedded ? 'panel flex flex-col' : 'glass-panel dock-motion fixed right-5 top-[64px] z-50 flex max-h-[78vh] w-[420px] max-w-[92vw] flex-col overflow-hidden rounded-[22px] shadow-dialog'}
      >
        <header className="flex items-center justify-between border-b border-border-subtle px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-accent-soft text-accent">
              <Layers className="h-4 w-4" strokeWidth={1.85} aria-hidden="true" />
            </span>
            <div>
              <h2 className="text-[13px] font-semibold text-ink-primary">实时筛选任务队列</h2>
              <p className="text-[11px] text-ink-muted">
                微阶段进度追踪 · 同人冲突裁决 · 单条重试
              </p>
            </div>
          </div>
          {!embedded && <Button
            variant="ghost"
            size="icon"
            onClick={() => toggleIsland(false)}
            aria-label="关闭任务队列浮层"
          >
            <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </Button>}
        </header>

        <div className="flex-1 space-y-3 overflow-y-auto overscroll-contain p-4">
          {activeBatchIds.length === 0 ? (
            <div className="rounded-card border border-dashed border-border-control bg-surface/65 p-8 text-center">
              <p className="text-xs font-semibold text-ink-primary">当前暂无进行中的筛选批次</p>
              <p className="mt-1 text-xs text-ink-muted">
                在聊天框或岗位页上传简历后，这里会实时展示解析、脱敏与打分进度，完成后自动刷新候选人榜单。
              </p>
            </div>
          ) : (
            activeBatchIds.map((batchId, idx) => {
              const query = batchQueries[idx]
              const items = query?.data?.items ?? []
              const doneCount = items.filter((i) => isTerminalStage(i.stage)).length
              return (
                <section
                  key={batchId}
                  className="rounded-card border border-border-subtle bg-surface/85 p-3.5"
                >
                  <div className="mb-2.5 flex items-center justify-between gap-2 border-b border-border-subtle pb-2">
                    <span className="truncate text-xs font-semibold text-ink-primary">
                      上传批次 #{activeBatchIds.length - idx}
                      {items.length > 0 ? `（已完成 ${doneCount}/${items.length} 份）` : ''}
                    </span>
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => void query?.refetch()}
                        aria-label="刷新批次状态"
                        className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-elevated-muted hover:text-ink-primary"
                      >
                        <RefreshCw className="h-3 w-3" strokeWidth={1.85} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => removeBatchId(batchId)}
                        aria-label="移除该批次记录"
                        className="inline-flex h-6 w-6 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-danger-bg hover:text-danger-fg"
                      >
                        <Trash2 className="h-3 w-3" strokeWidth={1.85} aria-hidden="true" />
                      </button>
                    </div>
                  </div>

                  {query?.isLoading ? (
                    <div className="flex items-center gap-2 py-3 text-xs text-ink-secondary">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" aria-hidden="true" />
                      <span>正在同步队列状态...</span>
                    </div>
                  ) : query?.isError ? (
                    <div className="rounded-control border border-danger-border bg-danger-bg p-2.5 text-xs text-danger-fg">
                      {(query.error as Error)?.message || '读取批次状态失败'}
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {items.map((item) => (
                        <div
                          key={item.itemId}
                          className="rounded-control border border-border-subtle bg-canvas/80 p-2.5 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate font-mono font-semibold text-ink-primary">
                              {role === 'hr_admin' && item.originalFilename
                                ? `${item.displayCode} · ${item.originalFilename}`
                                : item.displayCode}
                            </span>
                            {item.stage === 'completed' && item.errorMessage ? (
                              <Badge variant="warning">
                                <AlertTriangle className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                                <span>已隔离</span>
                              </Badge>
                            ) : item.stage === 'completed' ? (
                              <Badge variant="success">
                                <CheckCircle2 className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                                <span>完成</span>
                              </Badge>
                            ) : item.stage === 'person_conflict' ||
                              item.stage === 'prompt_injection_locked' ? (
                              <Badge variant="warning">
                                <AlertTriangle className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                                <span>{item.stage === 'person_conflict' ? '冲突' : '隔离'}</span>
                              </Badge>
                            ) : item.stage === 'timeout_failed' ? (
                              <Badge variant="danger">
                                <XCircle className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                                <span>失败</span>
                              </Badge>
                            ) : (
                              <Badge variant="calibrated">
                                <Loader2 className="h-3 w-3 animate-spin" strokeWidth={1.75} aria-hidden="true" />
                                <span className="tabular-nums-strict">{item.progress}%</span>
                              </Badge>
                            )}
                          </div>

                          <div className="mt-1 text-[11px] text-ink-secondary">
                            {item.stage === 'completed' && item.errorMessage
                              ? '已移入异常文档隔离区（不占候选人编号）'
                              : STAGE_LABEL[item.stage]}
                          </div>

                          {!isTerminalStage(item.stage) && (
                            <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-elevated-muted">
                              <div
                                className="h-full rounded-full bg-accent transition-all duration-300"
                                style={{ width: `${Math.min(100, Math.max(4, item.progress))}%` }}
                              />
                            </div>
                          )}

                          {item.errorMessage && (
                            <p className="mt-1.5 text-[11px] text-danger-fg">{item.errorMessage}</p>
                          )}

                          {item.stage === 'person_conflict' && role === 'hr_admin' && (
                            <div className="mt-2.5 flex flex-wrap gap-1.5">
                              <Button
                                variant="primary"
                                size="sm"
                                loading={busyItemId === item.itemId}
                                onClick={() =>
                                  void handleResolveConflict(batchId, item.itemId, 'overwrite_reassess')
                                }
                              >
                                覆盖并重评
                              </Button>
                              <Button
                                variant="default"
                                size="sm"
                                loading={busyItemId === item.itemId}
                                onClick={() =>
                                  void handleResolveConflict(batchId, item.itemId, 'keep_existing_skip')
                                }
                              >
                                保留原记录跳过
                              </Button>
                            </div>
                          )}

                          {item.stage === 'timeout_failed' && role === 'hr_admin' && (
                            <div className="mt-2">
                              <Button
                                variant="default"
                                size="sm"
                                loading={busyItemId === item.itemId}
                                onClick={() => void handleRetryItem(batchId, item.itemId)}
                              >
                                重试该文件
                              </Button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )
            })
          )}
        </div>
      </aside>
    </>
  )
}
